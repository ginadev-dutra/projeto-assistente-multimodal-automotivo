import hashlib
import os
import re
import time
import unicodedata
from pathlib import Path

import chromadb
from google import genai
from pypdf import PdfReader

from src.config import (
    CHROMA_PERSIST_DIR,
    EMBEDDING_MODEL,
    EMBEDDING_PROVIDER,
    FASTEMBED_MODEL,
    GEMINI_API_KEY,
    RAG_MIN_SIMILARITY,
    UPLOAD_EMBEDDING_PROVIDER,
)
from src.services.usage_service import record_api_call

ROOT = Path(__file__).resolve().parents[2]
_UNSET = object()
MIN_PAGE_CHARS = 50
DEFAULT_VEHICLE = 'geral'
RRF_CONSTANT = 60
RRF_CANDIDATES = 20
STOP_WORDS = set(
    'a ao aos as com como da das de do dos e em entre essa esse esta este eu '
    'foi isso na nas no nos num numa o os ou para pela pelas pelo pelos pode '
    'por qual quando que se sem sua suas tem um uma voce'.split()
)


def normalize_tokens(text: str) -> list[str]:
    decomposed = unicodedata.normalize('NFKD', (text or '').casefold())
    cleaned = ''.join(char for char in decomposed if not unicodedata.combining(char))
    return re.findall(r'(?u)\b\w+\b', cleaned)


def keyword_tokens(text: str) -> list[str]:
    return [t for t in normalize_tokens(text) if t not in STOP_WORDS and len(t) > 2]


class GoogleGenAIEmbeddingFunction:
    """Função de embedding para ChromaDB usando Google GenAI (Free Tier eligible)."""

    def __init__(
        self,
        api_key: str = GEMINI_API_KEY,
        model_name: str = EMBEDDING_MODEL,
        batch_size: int = 32,
        client=None,
    ):
        self.model_name = model_name
        self.batch_size = batch_size
        self.client = client or (genai.Client(api_key=api_key) if api_key else None)

    def name(self) -> str:
        safe = re.sub(r'[^a-zA-Z0-9_-]+', '_', self.model_name)
        return f'google_{safe}'

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        if not self.client:
            raise RuntimeError('GEMINI_API_KEY não configurada para gerar embeddings.')
        last_error = None
        for attempt in range(5):
            started = time.perf_counter()
            try:
                response = self.client.models.embed_content(
                    model=self.model_name,
                    contents=batch,
                )
                vectors = [list(item.values) for item in response.embeddings]
                approx_tokens = max(1, sum(len(text) for text in batch) // 4)
                record_api_call(
                    request_id='rag-embedding',
                    modality='rag',
                    provider='gemini',
                    model=self.model_name,
                    operation='embed_content',
                    status='success',
                    input_tokens=approx_tokens,
                    output_tokens=0,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                return vectors
            except Exception as error:
                last_error = error
                record_api_call(
                    request_id='rag-embedding',
                    modality='rag',
                    provider='gemini',
                    model=self.model_name,
                    operation='embed_content',
                    status='error',
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_type=type(error).__name__,
                )
                if attempt < 4:
                    msg = str(error)
                    match = re.search(r'retry in (\d+(?:\.\d+)?)s', msg, re.I)
                    wait_s = float(match.group(1)) + 2.0 if ('429' in msg and match) else (
                        45.0 if '429' in msg or 'RESOURCE_EXHAUSTED' in msg else float(2 ** attempt)
                    )
                    time.sleep(wait_s)
        raise last_error

    def __call__(self, input: list[str]) -> list[list[float]]:
        texts = list(input)
        if not texts:
            return []
        vectors = []
        for start in range(0, len(texts), self.batch_size):
            vectors.extend(self._embed_batch(texts[start : start + self.batch_size]))
        return vectors

    def embed_query(self, input: list[str]) -> list[list[float]]:
        return self(input)


class FastEmbedFunction:
    """Embeddings locais (ONNX Runtime, sem PyTorch) para indexação rápida (~37s / 270 págs)."""

    def __init__(self, model_name: str = FASTEMBED_MODEL, cache_dir: str | None = None):
        self.model_name = model_name
        self.cache_dir = cache_dir or str(ROOT / '.modelos')
        self._model = None

    def name(self) -> str:
        safe = re.sub(r'[^a-zA-Z0-9_-]+', '_', self.model_name)
        return f'fastembed_{safe}'

    def _get_model(self):
        if self._model is None:
            os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
            from fastembed import TextEmbedding
            Path(self.cache_dir).mkdir(parents=True, exist_ok=True)
            self._model = TextEmbedding(model_name=self.model_name, cache_dir=self.cache_dir)
        return self._model

    def __call__(self, input: list[str]) -> list[list[float]]:
        texts = list(input)
        if not texts:
            return []
        return [list(vec) for vec in self._get_model().embed(texts, batch_size=32)]

    def embed_query(self, input: list[str]) -> list[list[float]]:
        return self(input)


def _resolve_embedding_function(embedding_provider: str, embedding_model: str, embedding_function):
    if embedding_function is not None:
        return embedding_function
    if embedding_provider == 'fastembed':
        return FastEmbedFunction(model_name=FASTEMBED_MODEL)
    if embedding_provider == 'google' and GEMINI_API_KEY:
        return GoogleGenAIEmbeddingFunction(api_key=GEMINI_API_KEY, model_name=embedding_model)
    return None


def _compute_entries_hash(entries: list[tuple[Path, str]], embed_label: str) -> str:
    """Preserva o hash original para arquivos na raiz ('geral') e inclui veículo para subpastas."""
    digest = hashlib.sha256()
    digest.update(embed_label.encode('utf-8'))
    for path, vehicle in sorted(entries, key=lambda item: (item[1], item[0].name)):
        if vehicle != DEFAULT_VEHICLE:
            digest.update(vehicle.encode('utf-8'))
        digest.update(path.name.encode('utf-8'))
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


class RAGService:
    def __init__(
        self,
        manuals_dir: str = 'manuals',
        persist_dir: str | None | object = _UNSET,
        embedding_provider: str | None = None,
        embedding_model: str | None = None,
        embedding_function=None,
        upload_embedding_function=None,
    ):
        self.manuals_dir = manuals_dir
        self.persist_dir = str(ROOT / CHROMA_PERSIST_DIR) if persist_dir is _UNSET else persist_dir
        self.embedding_provider = (embedding_provider or EMBEDDING_PROVIDER).lower()
        self.embedding_model = embedding_model or EMBEDDING_MODEL
        self.embedding_function = _resolve_embedding_function(
            self.embedding_provider, self.embedding_model, embedding_function
        )
        if upload_embedding_function is not None:
            self.upload_embedding_function = upload_embedding_function
        elif embedding_function is not None:
            self.upload_embedding_function = embedding_function
        elif UPLOAD_EMBEDDING_PROVIDER == 'fastembed':
            self.upload_embedding_function = FastEmbedFunction(model_name=FASTEMBED_MODEL)
        else:
            self.upload_embedding_function = self.embedding_function

        self.embed_label = (
            self.embedding_function.name()
            if self.embedding_function is not None and hasattr(self.embedding_function, 'name')
            else 'chroma_default'
        )
        self.active_uses_fastembed = False

        self._chroma_client = None
        self.collection = None
        if self.persist_dir is None:
            self._chroma_client = chromadb.Client()
            self.collection = self._get_or_create_collection('manuals_vectorstore')
        self.indexed = False
        self.indexed_vehicle = _UNSET
        self.active_manual_label = 'Manual padrão (manuals/)'
        self.active_page_count = 0
        self.active_is_custom = False
        self._bm25_cache = {}

    @property
    def chroma_client(self):
        if self._chroma_client is None:
            if self.persist_dir:
                Path(self.persist_dir).mkdir(parents=True, exist_ok=True)
                self._chroma_client = chromadb.PersistentClient(path=self.persist_dir)
            else:
                self._chroma_client = chromadb.Client()
        return self._chroma_client

    @chroma_client.setter
    def chroma_client(self, value):
        self._chroma_client = value

    def _get_or_create_collection(self, name: str, embedding_function=_UNSET):
        ef = self.embedding_function if embedding_function is _UNSET else embedding_function
        kwargs = {'name': name, 'metadata': {'hnsw:space': 'cosine'}}
        if ef is not None:
            kwargs['embedding_function'] = ef
        return self.chroma_client.get_or_create_collection(**kwargs)

    def _pdf_files(self) -> list[tuple[Path, str]]:
        manuals_path = Path(self.manuals_dir)
        if not manuals_path.exists():
            manuals_path.mkdir(parents=True, exist_ok=True)
            return []
        found = []
        for folder, _, files in os.walk(manuals_path):
            relative = os.path.relpath(folder, manuals_path)
            vehicle = DEFAULT_VEHICLE if relative == '.' else relative.split(os.sep)[0].lower()
            for file in files:
                if file.lower().endswith('.pdf'):
                    found.append((Path(folder) / file, vehicle))
        return sorted(found, key=lambda item: (item[1], item[0].name))

    def list_vehicles(self) -> list[str]:
        return sorted({vehicle for _, vehicle in self._pdf_files()})

    def _manuals_signature(self) -> str:
        model_label = getattr(self.embedding_function, 'model_name', None) or self.embed_label
        parts = [model_label]
        for path, vehicle in self._pdf_files():
            stat = path.stat()
            parts.append(f'{vehicle}/{path.name}:{stat.st_size}:{int(stat.st_mtime)}')
        return hashlib.sha256('|'.join(parts).encode('utf-8')).hexdigest()[:12]

    def _index_pdf_entries(
        self,
        entries: list[tuple[Path, str]],
        label: str,
        is_custom: bool = False,
        embedding_function=_UNSET,
    ):
        if not entries:
            self.indexed = False
            self.active_page_count = 0
            return

        ef = self.embedding_function if embedding_function is _UNSET else embedding_function
        ef_label = ef.name() if ef is not None and hasattr(ef, 'name') else 'chroma_default'
        collection_name = f"manual_{_compute_entries_hash(entries, ef_label)}"
        self.collection = self._get_or_create_collection(collection_name, embedding_function=ef)
        self.active_manual_label = label
        self.active_is_custom = is_custom
        self.active_uses_fastembed = isinstance(ef, FastEmbedFunction)
        self._bm25_cache = {}

        documents = []
        metadatas = []
        ids = []
        for pdf_path, vehicle in entries:
            reader = PdfReader(str(pdf_path))
            for i, page in enumerate(reader.pages):
                text = page.extract_text()
                if text and len(text.strip()) > MIN_PAGE_CHARS:
                    documents.append(text)
                    metadatas.append({'source': pdf_path.name, 'page': i + 1, 'vehicle': vehicle})
                    doc_id = (
                        f'{pdf_path.name}_p{i + 1}'
                        if vehicle == DEFAULT_VEHICLE
                        else f'{vehicle}/{pdf_path.name}_p{i + 1}'
                    )
                    ids.append(doc_id)

        if not documents:
            raise ValueError(
                'O PDF não contém texto extraível suficiente (pode ser um PDF escaneado como imagem).'
            )

        existing = self.collection.count()
        if existing >= len(documents):
            self.indexed = True
            self.active_page_count = existing
            return

        existing_ids = set(self.collection.get(include=[])['ids']) if existing > 0 else set()
        pending = [
            (doc, meta, doc_id)
            for doc, meta, doc_id in zip(documents, metadatas, ids)
            if doc_id not in existing_ids
        ]
        chunk_size = 20
        for start in range(0, len(pending), chunk_size):
            slice_items = pending[start : start + chunk_size]
            self.collection.add(
                documents=[item[0] for item in slice_items],
                metadatas=[item[1] for item in slice_items],
                ids=[item[2] for item in slice_items],
            )
        self.indexed = True
        self.active_page_count = len(documents)
        print(f'RAG Indexado com sucesso: {len(documents)} páginas de manuais ({collection_name}).')

    def index_manuals(self, vehicle: str | None = None):
        target = None if (not vehicle or vehicle == 'todos') else vehicle.lower()
        entries = self._pdf_files()
        if target is not None:
            entries = [item for item in entries if item[1] == target]
        if not entries:
            self.indexed = False
            self.active_page_count = 0
            return
        names = ', '.join(p.name for p, _ in entries)
        prefix = f'Veículo {target}: ' if target else 'Manual padrão: '
        self._index_pdf_entries(entries, label=f'{prefix}{names}', is_custom=False)
        self.indexed_vehicle = target

    def _ensure_indexed(self, vehicle: str | None = None):
        if self.active_is_custom:
            return
        target = None if (not vehicle or vehicle == 'todos') else vehicle.lower()
        if not self.indexed:
            self.index_manuals(vehicle=target)
        elif self.indexed_vehicle is not _UNSET and self.indexed_vehicle != target:
            self.index_manuals(vehicle=target)

    def load_pdf_file(self, pdf_path: str | Path) -> dict:
        path = Path(pdf_path)
        if not path.is_file():
            raise ValueError('O arquivo PDF informado não foi encontrado.')
        if path.suffix.lower() != '.pdf':
            raise ValueError('Envie um arquivo em formato PDF válido.')
        if path.stat().st_size > 50 * 1024 * 1024:
            raise ValueError('O PDF excede o limite de 50 MB para indexação.')
        self._index_pdf_entries(
            [(path, DEFAULT_VEHICLE)],
            label=f'Manual enviado: {path.name}',
            is_custom=True,
            embedding_function=self.upload_embedding_function,
        )
        self.indexed_vehicle = _UNSET
        return {
            'label': self.active_manual_label,
            'pages': self.active_page_count,
            'collection_name': self.collection.name,
        }

    def use_default_manual(self, vehicle: str | None = None) -> dict:
        self.active_is_custom = False
        self.index_manuals(vehicle=vehicle)
        return {
            'label': self.active_manual_label,
            'pages': self.active_page_count,
            'collection_name': self.collection.name,
        }

    def _lexical_ranking(
        self, query: str, limit: int, vehicle: str | None = None
    ) -> list[tuple[tuple[str, str, dict], float]]:
        cache_key = (self.collection.name, vehicle)
        if cache_key not in self._bm25_cache:
            from rank_bm25 import BM25Okapi
            where = {'vehicle': vehicle} if vehicle else None
            data = self.collection.get(where=where, include=['documents', 'metadatas'])
            pages = list(zip(data['ids'], data['documents'], data['metadatas']))
            bm25 = BM25Okapi([keyword_tokens(doc) for _, doc, _ in pages]) if pages else None
            self._bm25_cache[cache_key] = (pages, bm25)

        pages, bm25 = self._bm25_cache[cache_key]
        tokens = keyword_tokens(query)
        if bm25 is None or not tokens:
            return []
        scores = bm25.get_scores(tokens)
        order = sorted(range(len(scores)), key=lambda i: -scores[i])[:limit]
        return [(pages[i], float(scores[i])) for i in order if scores[i] > 0]

    def search_manual_with_scores(
        self,
        query: str,
        top_k: int = 3,
        mode: str = 'hibrida',
        vehicle: str | None = None,
    ) -> list[dict]:
        if not (query or '').strip():
            return []
        self._ensure_indexed(vehicle)
        if not self.indexed:
            return []

        vehicle_filter = None if (not vehicle or vehicle == 'todos' or self.active_is_custom) else vehicle.lower()
        where = {'vehicle': vehicle_filter} if vehicle_filter else None
        total = len(self.collection.get(where=where, include=[])['ids']) if where else self.collection.count()
        if total == 0:
            return []

        candidates = top_k if mode == 'semantica' else max(top_k, RRF_CANDIDATES)
        results = self.collection.query(
            query_texts=[query],
            n_results=min(candidates, total),
            where=where,
            include=['documents', 'metadatas', 'distances'],
        )
        ids = (results.get('ids') or [[]])[0]
        docs = (results.get('documents') or [[]])[0]
        metas = (results.get('metadatas') or [[]])[0]
        dists = (results.get('distances') or [[]])[0]

        dense_items = list(zip(ids, docs, metas, dists))
        if mode == 'semantica':
            return [
                {
                    'source': meta['source'],
                    'page': meta['page'],
                    'vehicle': meta.get('vehicle', DEFAULT_VEHICLE),
                    'text': doc,
                    'distance': float(dist),
                    'similarity': max(0.0, 1.0 - float(dist)),
                }
                for _, doc, meta, dist in dense_items[:top_k]
            ]

        semantic_sims = {
            doc_id: max(0.0, 1.0 - float(dist))
            for doc_id, _, _, dist in dense_items
        }
        dense_ranked = [(doc_id, doc, meta) for doc_id, doc, meta, _ in dense_items]
        lexical_with_scores = self._lexical_ranking(query, candidates, vehicle=vehicle_filter)
        lexical_ranked = [item for item, _ in lexical_with_scores]
        lexical_scores = {item[0]: score for item, score in lexical_with_scores}

        rrf_scores, by_id = {}, {}
        for ranking in (dense_ranked, lexical_ranked):
            for rank, item in enumerate(ranking, start=1):
                doc_id = item[0]
                rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (RRF_CONSTANT + rank)
                by_id[doc_id] = item

        # Guardrail semântico: não deixa trecho visto e considerado distante entrar só pelo BM25.
        ordered_ids = [
            doc_id
            for doc_id in sorted(
                rrf_scores,
                key=lambda did: (
                    round(rrf_scores[did], 12),
                    round(semantic_sims.get(did, 0.0), 6),
                    lexical_scores.get(did, 0.0),
                ),
                reverse=True,
            )
            if semantic_sims.get(doc_id, 1.0) >= 0.40
        ]
        hits = []
        for doc_id in ordered_ids[:top_k]:
            _, doc, meta = by_id[doc_id]
            sim = semantic_sims.get(doc_id, max(semantic_sims.values(), default=0.0) * 0.9)
            hits.append({
                'source': meta['source'],
                'page': meta['page'],
                'vehicle': meta.get('vehicle', DEFAULT_VEHICLE),
                'text': doc,
                'distance': max(0.0, 1.0 - sim),
                'similarity': sim,
                'rrf_score': rrf_scores[doc_id],
            })
        return hits

    def search_pages(self, query: str, top_k: int = 3, mode: str = 'hibrida', vehicle: str | None = None):
        """Compatibilidade: retorna [(id, texto, metadados)] filtrando por relevância mínima."""
        self._ensure_indexed(vehicle)
        if not self.indexed:
            return []
        hits = self.search_manual_with_scores(query=query, top_k=top_k, mode=mode, vehicle=vehicle)
        if not hits or max(h['similarity'] for h in hits) < 0.45:
            return []
        return [
            (
                f"{h['vehicle']}/{h['source']}_p{h['page']}",
                h['text'],
                {'source': h['source'], 'page': h['page'], 'vehicle': h['vehicle']},
            )
            for h in hits
        ]

    def search_manual(self, query: str, top_k: int = 3, vehicle: str | None = None) -> str:
        self._ensure_indexed(vehicle)
        if not self.indexed:
            return 'Nenhum manual técnico indexado na pasta /manuals.'
        hits = self.search_manual_with_scores(query=query, top_k=top_k, vehicle=vehicle)
        if not hits or max(h['similarity'] for h in hits) < 0.45:
            scope = f' do veículo "{vehicle}"' if vehicle else ''
            return f'Nenhum trecho do manual{scope} é relevante para esta consulta.'
        return '\n\n---\n\n'.join(
            f"[Fonte: {hit['source']} ({hit['vehicle']}) - Pág. {hit['page']} | Similaridade: {hit['similarity']:.2f}]\n{hit['text']}"
            for hit in hits
        )

    def search_manual_gated(
        self,
        query: str,
        top_k: int = 4,
        min_similarity: float | None = None,
        mode: str = 'hibrida',
        vehicle: str | None = None,
    ) -> dict:
        if not (query or '').strip():
            return {
                'sufficient': False,
                'max_similarity': 0.0,
                'pages': [],
                'hits': [],
                'context_text': (
                    '[AVISO DO GATE SEMÂNTICO: insumo insuficiente no manual — '
                    'consulta vazia ou fora do domínio automotivo. '
                    'Informe claramente que não há informações suficientes no manual.]'
                ),
            }
        default_threshold = 0.45 if getattr(self, 'active_uses_fastembed', False) else RAG_MIN_SIMILARITY
        threshold = default_threshold if min_similarity is None else min_similarity
        hits = self.search_manual_with_scores(query=query, top_k=top_k, mode=mode, vehicle=vehicle)
        if not hits:
            return {
                'sufficient': False,
                'max_similarity': 0.0,
                'pages': [],
                'hits': [],
                'context_text': 'Insumo insuficiente: nenhum manual técnico indexado.',
            }
        max_similarity = max(hit['similarity'] for hit in hits)
        pages = [hit['page'] for hit in hits]
        sufficient = max_similarity >= threshold
        formatted = '\n\n---\n\n'.join(
            f"[Fonte: {hit['source']} ({hit['vehicle']}) - Pág. {hit['page']} | Similaridade: {hit['similarity']:.2f}]\n{hit['text']}"
            for hit in hits
        )
        if not sufficient:
            formatted = (
                f"[AVISO DO GATE SEMÂNTICO: insumo insuficiente no manual — "
                f"maior similaridade={max_similarity:.2f} < limiar={threshold:.2f}. "
                f"Se não houver evidência clara na imagem, informe claramente que não há informações suficientes no manual.]\n\n"
                + formatted
            )
        return {
            'sufficient': sufficient,
            'max_similarity': max_similarity,
            'pages': pages,
            'hits': hits,
            'context_text': formatted,
        }
