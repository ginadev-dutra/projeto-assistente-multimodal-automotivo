import os
import gradio as gr
from pathlib import Path
from uuid import uuid4
from src.services.stt_service import STTService
from src.services.rag_service import RAGService
from src.services.llm_service import LLMProviderError, MultimodalLLMService
from src.schemas.diagnosis import requires_human_review
from src.services.memory_service import append_turn, format_history_for_prompt, format_history_for_ui
from src.services.usage_service import record_request_start

stt_service = STTService()
PROJECT_ROOT = Path(__file__).resolve().parents[1]
rag_service = RAGService(manuals_dir=str(PROJECT_ROOT / 'manuals'))
llm_service = MultimodalLLMService(prompt_version=os.getenv('PROMPT_VERSION', 'v4').strip().lower())

def render_report(report):
    actions = '\n'.join([f'- {act}' for act in report.acoes_recomendadas])
    body = f"""### 🚗 Diagnóstico Inteligente Veicular

**Símbolo Identificado:** {report.simbolo_identificado}  
**Nível de Urgência:** {report.gravidade_urgencia}

#### 📖 Significado (Manual Oficial):
{report.significado_manual}

#### 🛠️ Prognóstico Contextual:
{report.prognostico_contextual}

#### ✅ Ações Recomendadas:
{actions}

---
#### 📋 Resumo para Mecânico/Oficina:
> *{report.resumo_oficina}*
"""
    details = []
    if report.paginas_citadas:
        details.append('**Páginas do manual:** ' + ', '.join(str(p) for p in report.paginas_citadas))
    details.append(f'**Confiança da análise:** {report.confianca}')
    body += '\n\n' + '  \n'.join(details) + '\n'
    if requires_human_review(report):
        notice = (
            '> ⚠️ **Recomenda-se revisão humana.** Este caso é grave ou a análise tem baixa confiança. '
            'Não dependa só desta orientação: consulte a concessionária ou um mecânico antes de seguir.\n\n'
        )
        return notice + body
    return body


def vehicle_choices():
    vehicles = rag_service.list_vehicles()
    if not vehicles:
        return [('Manual padrão (manuals/)', 'todos')]
    items = []
    for v in vehicles:
        label = 'Manual padrão (raiz)' if v == 'geral' else v.replace('_', ' ').replace('-', ' ').title()
        items.append((label, v))
    if len(vehicles) > 1:
        items.append(('Todos os manuais carregados', 'todos'))
    return items


def process_diagnostic(image, audio, user_text, request_id, modality, history=None, vehicle=None):
    record_request_start(request_id, modality)
    history = list(history or [])
    # 1. Processa áudio se enviado
    transcribed_text = ''
    if audio:
        transcribed_text = stt_service.transcribe_audio(audio, request_id, modality)
    
    history_block = format_history_for_prompt(history)
    full_context = (
        f"Veículo selecionado: {vehicle or 'padrão'}\n"
        f"Histórico recente da conversa:\n{history_block}\n\n"
        f"Relato por escrito: {user_text or 'Nenhum'}\n"
        f"Transcrição do áudio: {transcribed_text or 'Nenhuma'}"
    )
    
    # 2. RAG em duas etapas (híbrido + gate semântico) no manual do veículo
    stage1_input = f"{user_text} {transcribed_text}".strip()
    stage1 = llm_service.extract_search_query(
        image_path=image,
        context_text=stage1_input or 'Foto do painel do veículo enviada sem texto.',
        request_id=request_id,
        modality=modality,
    )
    rag_query = stage1.query_busca_manual if stage1.eh_sobre_veiculo else ''
    rag_result = rag_service.search_manual_gated(
        query=rag_query, top_k=4, vehicle=vehicle
    )
    rag_context = rag_result['context_text']
    rag_debug = (
        f"[Etapa 1] Símbolo aparente: {stage1.simbolo_aparente} | "
        f"Query: {stage1.query_busca_manual} | "
        f"Insumo suficiente: {rag_result['sufficient']} (sim={rag_result['max_similarity']:.2f})\n\n"
        f"{rag_context}"
    )
    
    # 3. Envia imagens ao Gemini; consultas sem imagem usam o provedor configurado.
    try:
        report = llm_service.analyze_dashboard_alert(
            image_path=image,
            context_text=full_context,
            rag_context=rag_context,
            request_id=request_id,
            modality=modality,
        )
    except LLMProviderError as error:
        output_md = f"""### ⚠️ Não foi possível concluir a análise

{error}
"""
        return output_md, transcribed_text, rag_debug, history, format_history_for_ui(history)
    
    question_summary = (user_text or transcribed_text or 'Foto do painel').strip()
    updated_history = append_turn(history, question=question_summary, report=report)
    output_md = render_report(report)

    return output_md, transcribed_text, rag_debug, updated_history, format_history_for_ui(updated_history)

def get_modality(image, audio):
    if image and audio:
        return 'image+audio'
    if image:
        return 'image'
    if audio:
        return 'audio'
    return 'text'


def prepare_diagnostic(user_text, image, audio):
    return (
        user_text,
        str(uuid4()),
        get_modality(image, audio),
        gr.update(value='⏳ Analisando...', interactive=False),
        gr.update(value=''),
        gr.update(value=''),
        gr.update(value='')
    )

def handle_manual_upload(pdf_path, vehicle=None):
    if not pdf_path:
        info = rag_service.use_default_manual(vehicle=vehicle)
        return f"📘 **Manual ativo:** {info['label']} ({info['pages']} páginas indexadas)"
    try:
        info = rag_service.load_pdf_file(pdf_path)
        return f"📘 **Manual ativo:** {info['label']} ({info['pages']} páginas indexadas)"
    except (ValueError, OSError) as error:
        return f"⚠️ **Falha ao carregar manual:** {error}. Mantendo o manual anterior."


def handle_vehicle_change(vehicle, pdf_path):
    if pdf_path:
        return f"📘 **Manual ativo:** PDF enviado pelo usuário (filtro `{vehicle}` ignorado enquanto houver PDF enviado)"
    label = 'Todos os manuais carregados' if vehicle == 'todos' else vehicle.replace('_', ' ').replace('-', ' ').title()
    return f"📘 **Manual ativo:** {label} (será carregado sob demanda na consulta)"


def reset_diagnostic_button():
    return gr.update(value='🔍 Enviar', interactive=True)

def reset_diagnostic():
    return (
        gr.update(value=None),
        gr.update(value=None),
        gr.update(value=''),
        gr.update(value=''),
        gr.update(value=''),
        gr.update(value=None),
        gr.update(value='🔍 Enviar', interactive=True)
    )


def clear_session_history():
    return [], format_history_for_ui([])

with gr.Blocks(title='GuiaDeBordo IA Automotivo') as demo:
    gr.Markdown('# 🚘 GuiaDeBordo IA Automotivo')
    gr.Markdown('Faça o upload da foto do painel e descreva as circunstâncias por áudio ou texto.')
    
    with gr.Row():
        with gr.Column():
            gr.Markdown(
                '### 1️⃣ Manual do Veículo (Base do Diagnóstico)\n'
                '> 💡 **Dica importante:** informar ou enviar o manual em PDF do seu veículo como base '
                'ajuda muito no diagnóstico correto, permitindo consultar exatamente os alertas e procedimentos do modelo.'
            )
            manual_input = gr.File(
                label='📄 1º Passo — Inserir Manual do Veículo (PDF opcional)',
                file_types=['.pdf'],
                type='filepath',
            )
            choices = vehicle_choices()
            vehicle_input = gr.Dropdown(
                choices=choices,
                value=choices[0][1] if choices else 'todos',
                label='🚗 Filtro de Veículo (manuais em manuals/)',
            )
            manual_status = gr.Markdown('📘 **Manual ativo:** Manual padrão (`manuals/`)')
            gr.Markdown('### 2️⃣ Relato da Situação (Imagem, Áudio e/ou Texto)')
            img_input = gr.Image(type='filepath', label='📷 Foto do Painel / Alerta')
            audio_input = gr.Audio(sources=['microphone', 'upload'], type='filepath', label='🎙️ Gravação das Circunstâncias (Áudio)')
            text_input = gr.Textbox(lines=3, placeholder='Descreva a velocidade, barulho, clima ou comportamento do carro...', label='📝 Detalhes em Texto')
            btn_submit = gr.Button('🔍 Enviar', variant='primary')
            btn_new = gr.Button('🔄 Nova análise', variant='primary')
            btn_clear_history = gr.Button('🧹 Limpar histórico (janela 5 turnos)', variant='secondary')
            captured_text = gr.State()
            request_id_state = gr.State()
            modality_state = gr.State()
            history_state = gr.State([])
        
        with gr.Column():
            output_report = gr.Markdown(label='Diagnóstico')
            history_display = gr.Markdown(format_history_for_ui([]))
            with gr.Accordion('🔍 Detalhes Técnicos & RAG', open=False):
                transcription_out = gr.Textbox(label='Transcrição de Áudio (STT)')
                rag_out = gr.Textbox(label='Trechos do Manual Recuperados (RAG Multimodal)', lines=6)
                
    manual_input.change(
        fn=handle_manual_upload,
        inputs=[manual_input, vehicle_input],
        outputs=[manual_status],
    )

    vehicle_input.change(
        fn=handle_vehicle_change,
        inputs=[vehicle_input, manual_input],
        outputs=[manual_status],
    )

    btn_submit.click(
        fn=prepare_diagnostic,
        inputs=[text_input, img_input, audio_input],
        outputs=[
            captured_text,
            request_id_state,
            modality_state,
            btn_submit,
            output_report,
            transcription_out,
            rag_out
        ],
        queue=False
    ).then(
        fn=process_diagnostic,
        inputs=[img_input, audio_input, captured_text, request_id_state, modality_state, history_state, vehicle_input],
        outputs=[output_report, transcription_out, rag_out, history_state, history_display]
    ).then(
        fn=reset_diagnostic_button,
        outputs=[btn_submit]
    )

    btn_new.click(
        fn=reset_diagnostic,
        outputs=[
            img_input,
            audio_input,
            text_input,
            output_report,
            transcription_out,
            rag_out,
            btn_submit
        ]
    )

    btn_clear_history.click(
        fn=clear_session_history,
        outputs=[history_state, history_display],
    )

if __name__ == '__main__':
    share = os.getenv('GRADIO_SHARE', 'true').strip().lower() == 'true'
    demo.launch(share=share)
