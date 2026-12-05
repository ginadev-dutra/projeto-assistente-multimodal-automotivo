import hashlib
import os
import re
import unicodedata
from pathlib import Path

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from pypdf import PdfReader

from src.config import EMBEDDING_MODEL

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX_DIR = PROJECT_ROOT / 'dados' / 'indice' / 'chroma'
MODELS_DIR = PROJECT_ROOT / '.modelos'
DEFAULT_VEHICLE = 'geral'
RRF_CONSTANT = 60
RRF_CANDIDATES = 10
# Distância de cosseno (0 = idêntico). Calibrado em 10 perguntas do Polo (melhor página até 0,49) e em
# consultas fora de assunto (a partir de ~0,53): se nem o melhor trecho passa de MAX_BEST_DISTANCE,
# nada é considerado relevante; trechos individuais acima de MAX_ITEM_DISTANCE são descartados.
MAX_BEST_DISTANCE = 0.55
MAX_ITEM_DISTANCE = 0.60
NO_MANUALS_MESSAGE = 'Nenhum manual técnico indexado na pasta /manuals.'
NO_RELEVANT_MESSAGE = (
    'Nenhum trecho do manual{scope} é relevante para esta consulta. '
    'O manual não traz essa informação; use apenas orientação geral.'
)
STOP_WORDS = set(
    'a ao aos as com como da das de do dos e em entre essa esse esta este eu '
    'foi isso na nas no nos num numa o os ou para pela pelas pelo pelos pode '
    'por qual quando que se sem sua suas tem um uma voce'.split()
)


def normalize_tokens(text):
    normalized = unicodedata.normalize('NFKD', text.casefold())
    normalized = ''.join(char for char in normalized if not unicodedata.combining(char))
    return re.findall(r'(?u)\b\w+\b', normalized)


def keyword_tokens(text):
    return [t for t in normalize_tokens(text) if t not in STOP_WORDS and len(t) > 2]


class FastEmbedFunction(EmbeddingFunction[Documents]):
    """Embeddings locais (ONNX, sem PyTorch). O modelo é baixado para .modelos/ na primeira vez."""

    def __init__(self, model_name: str = EMBEDDING_MODEL):
        self.model_name = model_name
        self._model = None

    def __call__(self, input: Documents) -> Embeddings:
        if self._model is None:
            from fastembed import TextEmbedding
            print(f'Carregando o modelo de embeddings {self.model_name} (baixa na primeira vez)...')
            self._model = TextEmbedding(model_name=self.model_name, cache_dir=str(MODELS_DIR))
        return [vector for vector in self._model.embed(list(input), batch_size=32)]

    @staticmethod
    def name() -> str:
        return 'fastembed-local'

    def get_config(self):
        return {'model_name': self.model_name}

    @staticmethod
    def build_from_config(config):
        return FastEmbedFunction(config.get('model_name', EMBEDDING_MODEL))

    def default_space(self):
        return 'cosine'

    def supported_spaces(self):
        return ['cosine', 'l2', 'ip']


class RAGService:
    """RAG sobre os PDFs de `manuals/`: uma página por documento, busca híbrida (semântica + BM25).

    Cada subpasta de `manuals/` é um veículo (`manuals/polo/*.pdf`, `manuals/jeep/*.pdf`); PDFs soltos na
    raiz entram como veículo "geral". A busca pode ser restrita a um veículo.

    O índice Chroma é persistido em `dados/indice/chroma`. O nome da coleção carrega um hash do modelo de
    embeddings e dos PDFs (nome, tamanho, data); se qualquer um mudar, o índice é refeito sozinho.
    Com `persist_dir=None` o índice fica só em memória.
    """

    def __init__(self, manuals_dir: str = 'manuals', persist_dir=DEFAULT_INDEX_DIR):
        self.manuals_dir = manuals_dir
        self.embedding_function = FastEmbedFunction()
        if persist_dir is None:
            self.chroma_client = chromadb.EphemeralClient()
        else:
            Path(persist_dir).mkdir(parents=True, exist_ok=True)
            self.chroma_client = chromadb.PersistentClient(path=str(persist_dir))
        self.collection = None
        self.indexed = False
        self._bm25 = {}
        self._pages = []

    def _pdf_files(self):
        """[(caminho, veículo, arquivo)] de todos os PDFs, com o veículo vindo da subpasta."""
        found = []
        for folder, _, files in os.walk(self.manuals_dir):
            relative = os.path.relpath(folder, self.manuals_dir)
            vehicle = DEFAULT_VEHICLE if relative == '.' else relative.split(os.sep)[0].lower()
            for file in files:
                if file.lower().endswith('.pdf'):
                    found.append((os.path.join(folder, file), vehicle, file))
        return sorted(found)

    def list_vehicles(self):
        return sorted({vehicle for _, vehicle, _ in self._pdf_files()})

    def _prefix(self) -> str:
        folder = hashlib.sha256(os.path.abspath(self.manuals_dir).encode('utf-8')).hexdigest()[:6]
        return f'manuais_{folder}_'

    def _manuals_signature(self) -> str:
        parts = [self.embedding_function.model_name]
        for path, vehicle, file in self._pdf_files():
            stat = os.stat(path)
            parts.append(f'{vehicle}/{file}:{stat.st_size}:{int(stat.st_mtime)}')
        return hashlib.sha256('|'.join(parts).encode('utf-8')).hexdigest()[:12]

    def _read_pages(self):
        documents, metadatas, ids = [], [], []
        for path, vehicle, file in self._pdf_files():
            reader = PdfReader(path)
            for i, page in enumerate(reader.pages):
                text = page.extract_text()
                if text and len(text.strip()) > 50:
                    documents.append(text)
                    metadatas.append({'source': file, 'page': i + 1, 'vehicle': vehicle})
                    ids.append(f'{vehicle}/{file}_p{i + 1}')
        return documents, metadatas, ids

    def index_manuals(self):
        if not os.path.exists(self.manuals_dir):
            os.makedirs(self.manuals_dir, exist_ok=True)
            return

        prefix = self._prefix()
        name = prefix + self._manuals_signature()
        existing = [c.name if hasattr(c, 'name') else c for c in self.chroma_client.list_collections()]
        for old in existing:
            if old.startswith(prefix) and old != name:
                self.chroma_client.delete_collection(old)

        self.collection = self.chroma_client.get_or_create_collection(
            name=name,
            embedding_function=self.embedding_function,
            configuration={'hnsw': {'space': 'cosine'}},
        )
        self._bm25 = {}

        if self.collection.count() > 0:
            self.indexed = True
            print(f'RAG: índice existente reutilizado ({self.collection.count()} páginas).')
            return

        documents, metadatas, ids = self._read_pages()
        if not documents:
            return
        batch = 64
        for start in range(0, len(documents), batch):
            end = start + batch
            self.collection.add(
                documents=documents[start:end], metadatas=metadatas[start:end], ids=ids[start:end]
            )
        self.indexed = True
        print(f'RAG indexado com sucesso: {len(documents)} páginas de manuais.')

    def _lexical_ranking(self, query: str, limit: int, vehicle=None):
        if vehicle not in self._bm25:
            from rank_bm25 import BM25Okapi
            data = self.collection.get(
                where={'vehicle': vehicle} if vehicle else None, include=['documents', 'metadatas']
            )
            pages = list(zip(data['ids'], data['documents'], data['metadatas']))
            self._bm25[vehicle] = (pages, BM25Okapi([keyword_tokens(doc) for _, doc, _ in pages]) if pages else None)
        pages, bm25 = self._bm25[vehicle]
        tokens = keyword_tokens(query)
        if bm25 is None or not tokens:
            return []
        scores = bm25.get_scores(tokens)
        order = sorted(range(len(scores)), key=lambda i: -scores[i])[:limit]
        return [pages[i] for i in order if scores[i] > 0]

    def search_pages(self, query: str, top_k: int = 3, mode: str = 'hibrida', vehicle=None):
        """Devolve [(id, texto, metadados)] das páginas mais relevantes, opcionalmente de um só veículo."""
        if not self.indexed:
            self.index_manuals()
        if not self.indexed:
            return []

        vehicle = vehicle.lower() if vehicle else None
        total = len(self.collection.get(where={'vehicle': vehicle}, include=[])['ids']) if vehicle else self.collection.count()
        if total == 0:
            return []
        candidates = max(top_k, RRF_CANDIDATES)
        result = self.collection.query(
            query_texts=[query], n_results=min(candidates, total),
            where={'vehicle': vehicle} if vehicle else None,
            include=['documents', 'metadatas', 'distances'],
        )
        distances = dict(zip(result['ids'][0], result['distances'][0]))
        if not distances or min(distances.values()) > MAX_BEST_DISTANCE:
            return []
        semantic = [
            item for item in zip(result['ids'][0], result['documents'][0], result['metadatas'][0])
            if distances[item[0]] <= MAX_ITEM_DISTANCE
        ]
        if mode == 'semantica':
            return semantic[:top_k]

        scores, by_id = {}, {}
        for ranking in (semantic, self._lexical_ranking(query, candidates, vehicle)):
            for rank, item in enumerate(ranking, start=1):
                scores[item[0]] = scores.get(item[0], 0) + 1 / (RRF_CONSTANT + rank)
                by_id[item[0]] = item
        # Trecho que a busca semântica viu e achou distante não entra, mesmo que o BM25 o tenha trazido.
        ranked = [i for i in sorted(scores, key=scores.get, reverse=True) if distances.get(i, 0) <= MAX_ITEM_DISTANCE]
        return [by_id[i] for i in ranked[:top_k]]

    def search_manual(self, query: str, top_k: int = 3, vehicle=None) -> str:
        pages = self.search_pages(query, top_k, vehicle=vehicle)
        if not pages:
            if not self.indexed:
                return NO_MANUALS_MESSAGE
            return NO_RELEVANT_MESSAGE.format(scope=f' do veículo "{vehicle}"' if vehicle else '')
        return '\n\n---\n\n'.join(
            f"[Fonte: {meta['source']} ({meta['vehicle']}) - Pág. {meta['page']}]\n{doc}" for _, doc, meta in pages
        )
