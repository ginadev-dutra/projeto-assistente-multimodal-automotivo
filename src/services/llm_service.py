import base64, hashlib, io, json, os, time
from pathlib import Path
from google import genai
from google.genai import types
from openai import OpenAI
from PIL import Image
from src.config import GEMINI_API_KEY, GROQ_API_KEY, GROQ_MODEL, GROQ_VISION_MODEL, DEFAULT_MODEL, PROVEDOR, PROMPT_VERSION
from src.schemas.diagnosis import DiagnosticReport, Stage1Query, sanitize_report_citations
from src.services.usage_service import record_api_call

PROJECT_ROOT = Path(__file__).resolve().parents[2]
def _read_prompt(name, version):
    path = PROJECT_ROOT / 'prompts' / f'{name}_{version}.txt'
    if not path.is_file():
        raise ValueError(f"Versão de prompt desconhecida: '{version}' (arquivo {path.name} não existe)")
    return path.read_text(encoding='utf-8')


def load_diagnosis_prompt(version):
    return _read_prompt('diagnostico', version)


def load_groq_prompt(version):
    return _read_prompt('groq_json', version)


DIAGNOSIS_PROMPT = load_diagnosis_prompt(PROMPT_VERSION)
GROQ_JSON_PROMPT = load_groq_prompt(PROMPT_VERSION)
STAGE1_PROMPT = _read_prompt('etapa1_busca', 'v1')


class LLMProviderError(RuntimeError):
    pass


class MultimodalLLMService:
    def __init__(self, prompt_version=None):
        version = prompt_version or PROMPT_VERSION
        self.diagnosis_prompt = load_diagnosis_prompt(version)
        self.groq_prompt = load_groq_prompt(version)
        self.client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
        self.groq_client = OpenAI(
            api_key=GROQ_API_KEY,
            base_url='https://api.groq.com/openai/v1'
        ) if GROQ_API_KEY else None
        self.cache = {}
        self.fallback_models = [
            DEFAULT_MODEL,
            'gemini-3.7-flash',
            'gemini-3.1-flash-lite',
            'gemini-3.5-flash-lite',
        ]
        self.stage1_models = [
            'gemini-3.5-flash-lite',
            'gemini-3.1-flash-lite',
            DEFAULT_MODEL,
        ]

    def _normalize_actions(self, report_dict):
        actions = report_dict.get('acoes_recomendadas', [])
        if isinstance(actions, str):
            text = actions.strip()
            if text:
                parts = text.replace('•', '\n').split('\n')
                normalized = []
                for part in parts:
                    item = part.strip()
                    item = item.lstrip('0123456789.-) ')
                    if item:
                        normalized.append(item)
                report_dict['acoes_recomendadas'] = normalized
            else:
                report_dict['acoes_recomendadas'] = []
        return report_dict

    @staticmethod
    def _image_to_data_url(img):
        buffer = io.BytesIO()
        img.convert('RGB').save(buffer, format='JPEG', quality=90)
        encoded = base64.b64encode(buffer.getvalue()).decode('ascii')
        return f'data:image/jpeg;base64,{encoded}'

    def _generate_groq(self, user_content, request_id, modality, sample_type='observed', img=None):
        groq_client = getattr(self, 'groq_client', None)
        if not groq_client:
            return None
        model_name = GROQ_VISION_MODEL if img is not None else GROQ_MODEL
        payload = user_content
        if img is not None:
            payload = [
                {'type': 'text', 'text': user_content},
                {'type': 'image_url', 'image_url': {'url': self._image_to_data_url(img)}},
            ]
        # No gpt-oss o raciocínio divide o limite de max_tokens com o JSON; 'low' evita JSON truncado.
        extra = {'reasoning_effort': 'low'} if img is None else {}
        groq_response = None
        for attempt in range(2):  # 400 json_validate_failed do Groq é intermitente; uma nova tentativa resolve
            started = time.perf_counter()
            try:
                groq_response = groq_client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {'role': 'system', 'content': getattr(self, 'groq_prompt', GROQ_JSON_PROMPT)},
                        {'role': 'user', 'content': payload}
                    ],
                    response_format={'type': 'json_object'},
                    temperature=0.2,
                    max_tokens=900,
                    **extra,
                )
                break
            except Exception as e:
                record_api_call(
                    request_id=request_id,
                    modality=modality,
                    provider='groq',
                    model=model_name,
                    operation='chat_completion',
                    status='error',
                    latency_ms=(time.perf_counter() - started) * 1000,
                    sample_type=sample_type,
                    error_type=type(e).__name__,
                )
                print(f'Tentativa {attempt + 1} Groq com {model_name} falhou: {e}')
        if groq_response is None:
            return None

        usage = groq_response.usage
        record_api_call(
            request_id=request_id,
            modality=modality,
            provider='groq',
            model=model_name,
            operation='chat_completion',
            status='success',
            input_tokens=getattr(usage, 'prompt_tokens', None),
            output_tokens=getattr(usage, 'completion_tokens', None),
            latency_ms=(time.perf_counter() - started) * 1000,
            sample_type=sample_type,
        )
        try:
            report_dict = self._normalize_actions(
                json.loads(groq_response.choices[0].message.content)
            )
            return DiagnosticReport(**report_dict)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            print(f'Resposta Groq inválida para o esquema: {type(error).__name__}')
            return None

    def _generate_gemini(self, contents, request_id, modality):
        if not self.client:
            return None

        for model_name in dict.fromkeys(self.fallback_models):
            for attempt in range(2):
                started = time.perf_counter()
                try:
                    response = self.client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            response_mime_type='application/json',
                            response_schema=DiagnosticReport,
                            temperature=0.2
                        )
                    )
                except Exception as e:
                    record_api_call(
                        request_id=request_id,
                        modality=modality,
                        provider='gemini',
                        model=model_name,
                        operation='generate_content',
                        status='error',
                        latency_ms=(time.perf_counter() - started) * 1000,
                        error_type=type(e).__name__,
                    )
                    print(f'Tentativa {attempt + 1} com {model_name} falhou: {e}')
                    if attempt == 0:
                        time.sleep(2)
                    continue

                usage = getattr(response, 'usage_metadata', None)
                record_api_call(
                    request_id=request_id,
                    modality=modality,
                    provider='gemini',
                    model=model_name,
                    operation='generate_content',
                    status='success',
                    input_tokens=getattr(usage, 'prompt_token_count', None),
                    output_tokens=getattr(usage, 'candidates_token_count', None),
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                try:
                    return DiagnosticReport(**json.loads(response.text))
                except (json.JSONDecodeError, TypeError, ValueError) as error:
                    print(f'Resposta Gemini inválida para o esquema: {type(error).__name__}')
        return None

    def _generate_cache_key(self, prompt: str, image_path: str = None) -> str:
        content_str = prompt + (image_path if image_path else '')
        return hashlib.sha256(content_str.encode('utf-8')).hexdigest()

    def extract_search_query(
        self,
        image_path: str | None,
        context_text: str,
        request_id: str,
        modality: str,
    ) -> Stage1Query:
        """Etapa 1 do RAG: formula consulta técnica a partir da imagem e/ou relato."""
        fallback_text = ' '.join((context_text or '').split())[:180] or 'luzes de advertência painel automotivo'
        fallback = Stage1Query(
            simbolo_aparente='Consulta automotiva',
            query_busca_manual=fallback_text,
            eh_sobre_veiculo=True,
        )

        if image_path and os.path.exists(image_path) and self.client:
            try:
                with Image.open(image_path) as image:
                    image.load()
                    img = image.copy()
            except OSError:
                return fallback
            try:
                prompt_text = f"{STAGE1_PROMPT}\n\n--- CONTEXTO ---\n{context_text}"
                models_to_try = getattr(self, 'stage1_models', None) or getattr(self, 'fallback_models', [])
                for model_name in dict.fromkeys(models_to_try):
                    started = time.perf_counter()
                    try:
                        response = self.client.models.generate_content(
                            model=model_name,
                            contents=[prompt_text, img],
                            config=types.GenerateContentConfig(
                                response_mime_type='application/json',
                                response_schema=Stage1Query,
                                temperature=0.1,
                            ),
                        )
                        usage = getattr(response, 'usage_metadata', None)
                        record_api_call(
                            request_id=request_id,
                            modality=modality,
                            provider='gemini',
                            model=model_name,
                            operation='stage1_query',
                            status='success',
                            input_tokens=getattr(usage, 'prompt_token_count', None),
                            output_tokens=getattr(usage, 'candidates_token_count', None),
                            latency_ms=(time.perf_counter() - started) * 1000,
                        )
                        return Stage1Query(**json.loads(response.text))
                    except Exception as error:
                        record_api_call(
                            request_id=request_id,
                            modality=modality,
                            provider='gemini',
                            model=model_name,
                            operation='stage1_query',
                            status='error',
                            latency_ms=(time.perf_counter() - started) * 1000,
                            error_type=type(error).__name__,
                        )
            finally:
                img.close()

        if not image_path and self.groq_client:
            started = time.perf_counter()
            try:
                groq_resp = self.groq_client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=[
                        {'role': 'system', 'content': STAGE1_PROMPT},
                        {'role': 'user', 'content': context_text},
                    ],
                    response_format={'type': 'json_object'},
                    temperature=0.1,
                )
                usage = groq_resp.usage
                record_api_call(
                    request_id=request_id,
                    modality=modality,
                    provider='groq',
                    model=GROQ_MODEL,
                    operation='stage1_query',
                    status='success',
                    input_tokens=getattr(usage, 'prompt_tokens', None),
                    output_tokens=getattr(usage, 'completion_tokens', None),
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                return Stage1Query(**json.loads(groq_resp.choices[0].message.content))
            except Exception as error:
                record_api_call(
                    request_id=request_id,
                    modality=modality,
                    provider='groq',
                    model=GROQ_MODEL,
                    operation='stage1_query',
                    status='error',
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_type=type(error).__name__,
                )

        return fallback

    def manual_only_report(self, rag_context: str) -> DiagnosticReport:
        return self._manual_fallback(rag_context)

    def analyze_dashboard_alert(
        self,
        image_path: str,
        context_text: str,
        rag_context: str,
        request_id: str,
        modality: str,
    ) -> DiagnosticReport:
        cache_key = self._generate_cache_key(context_text + rag_context, image_path)
        if cache_key in self.cache:
            print('Retornando resposta do cache local...')
            record_api_call(
                request_id=request_id,
                modality=modality,
                provider='local',
                model='response-cache',
                operation='cache_lookup',
                status='cache_hit',
                input_tokens=0,
                output_tokens=0,
                latency_ms=0,
            )
            return self.cache[cache_key]

        if image_path:
            closing = (
                'Identifique a luz de aviso na imagem do painel e forneça a análise completa '
                'de acordo com o esquema requerido, respeitando os limites de tamanho.'
            )
        else:
            closing = (
                'Não há imagem do painel: baseie-se no relato e nos trechos do manual, sem supor '
                'um símbolo, e forneça a análise de acordo com o esquema requerido, respeitando '
                'os limites de tamanho.'
            )
        user_content = (
            f"{getattr(self, 'diagnosis_prompt', DIAGNOSIS_PROMPT)}\n\n"
            f"--- CONTEXTO DO MOTORISTA (Relato/Áudio) ---\n"
            f"{context_text}\n\n"
            f"--- CONTEXTO EXTRAÍDO DO MANUAL TÉCNICO (RAG) ---\n"
            f"{rag_context}\n\n"
            f"{closing}"
        )

        contents = [user_content]
        if image_path:
            if not os.path.exists(image_path):
                raise LLMProviderError('O arquivo da imagem não está mais disponível. Envie a foto novamente.')
            try:
                with Image.open(image_path) as image:
                    image.verify()
                with Image.open(image_path) as image:
                    image.load()
                    img = image.copy()
            except OSError as error:
                raise LLMProviderError('O arquivo enviado não é uma imagem válida. Envie outra foto.') from error
            contents.append(img)

        if image_path:
            try:
                report = self._generate_gemini(contents, request_id, modality)
                if not report and getattr(self, 'groq_client', None):
                    report = self._generate_groq(user_content, request_id, modality, img=img)
            finally:
                img.close()
            if not report:
                raise LLMProviderError(
                    'Não foi possível analisar a imagem porque o Gemini está indisponível '
                    'e nenhum provedor com visão respondeu. '
                    'A foto não foi processada; tente novamente mais tarde.'
                )
        else:
            providers = ('groq', 'gemini') if PROVEDOR == 'groq' else ('gemini', 'groq')
            report = None
            for provider in providers:
                if provider == 'groq':
                    report = self._generate_groq(user_content, request_id, modality)
                else:
                    report = self._generate_gemini(contents, request_id, modality)
                if report:
                    break

            if not report:
                raise LLMProviderError(
                    'Os provedores de IA estão indisponíveis. Consulte os trechos recuperados '
                    'do manual ou tente novamente mais tarde.'
                )

        report = sanitize_report_citations(report, rag_context)
        self.cache[cache_key] = report
        return report

    def _manual_fallback(self, rag_context: str) -> DiagnosticReport:
        extracted_context = rag_context.strip() if rag_context else ''
        return DiagnosticReport(
            simbolo_identificado='Consulta ao manual técnico',
            gravidade_urgencia='Não determinada',
            significado_manual=extracted_context or 'Nenhum trecho do manual foi encontrado.',
            prognostico_contextual='Resposta gerada pelo RAG sem processamento adicional de IA.',
            acoes_recomendadas=[
                'Leia o trecho recuperado do manual',
                'Confirme a versão e a página do seu veículo'
            ],
            resumo_oficina=extracted_context or 'Nenhum trecho técnico localizado.'
        )
