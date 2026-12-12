import os
import uuid

import anthropic
import streamlit as st
from fastembed import TextEmbedding

import agent
import config
import db
import rag

st.set_page_config(page_title="통일부 보도자료 RAG", page_icon=":material/search:")


@st.cache_resource
def get_embedder() -> TextEmbedding:
    return TextEmbedding(model_name=config.EMBED_MODEL)


@st.cache_resource
def get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


@st.cache_resource
def get_retriever() -> rag.Retriever:
    conn = db.connect()
    meta, matrix = db.load_index(conn)
    conn.close()
    return rag.Retriever(meta, matrix, get_embedder())


def render_sources(hits: list[dict]) -> None:
    for i, h in enumerate(hits, 1):
        with st.container(border=True):
            st.markdown(f"**[{h.get('n', i)}] {h['title']}**")
            st.caption(f"작성일 {h['wrt_ymd']} · 유사도 {h['score']:.3f}")
            st.write(h["content"])


st.title("통일부 보도자료 질의응답")
st.caption("Claude 에이전트가 검색 도구를 직접 호출해 통일부 보도자료를 찾고, 그 내용만 근거로 답합니다.")

# 사전 점검: 키와 인덱스가 준비됐는지 먼저 확인한다
if not os.environ.get("ANTHROPIC_API_KEY"):
    st.error("`ANTHROPIC_API_KEY`가 없습니다. `.env`에 키를 저장한 뒤 새로고침하세요.", icon=":material/key:")
    st.stop()

retriever = get_retriever()
if not retriever.meta:
    st.warning("인덱스가 비어 있습니다. 터미널에서 `python ingest.py`를 먼저 실행하세요.", icon=":material/database:")
    st.stop()

with st.sidebar:
    st.header("설정")
    top_k = st.slider("검색할 청크 수 (top-k)", min_value=1, max_value=8, value=config.DEFAULT_TOP_K)
    n_docs = len({m["url"] for m in retriever.meta})
    st.metric("문서", f"{n_docs}건")
    st.metric("청크", f"{len(retriever.meta)}개")
    st.caption(f"임베딩: {config.EMBED_MODEL.split('/')[-1]}")
    st.caption(f"답변 모델: {config.CLAUDE_MODEL}")
    if st.button("대화 지우기", icon=":material/delete:"):
        st.session_state.messages = []
        st.rerun()

if "messages" not in st.session_state:
    st.session_state.messages = []

def step_line(ev: dict) -> str:
    period = f" · {ev['date_from'] or ''}~{ev['date_to'] or ''}" if ev["date_from"] or ev["date_to"] else ""
    found = f"{len(ev['results'])}개 청크" if ev["results"] else "결과 없음"
    return f"검색 \"{ev['query']}\"{period} → {found}"


for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg.get("steps"):
            with st.status(f"검색 {len(msg['steps'])}회", state="complete", expanded=False):
                for line in msg["steps"]:
                    st.write(line)
        st.markdown(msg["content"])
        if msg.get("sources"):
            with st.expander(f"답변에 쓴 근거 {len(msg['sources'])}개"):
                render_sources(msg["sources"])

if prompt := st.chat_input("보도자료에 대해 질문하세요", submit_mode="disable"):
    st.session_state.messages.append({"id": uuid.uuid4().hex, "role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        steps: list[str] = []
        final: dict | None = None
        try:
            with st.status("에이전트가 검색 도구를 사용하는 중", state="running") as status:
                for ev in agent.run(get_client(), retriever, prompt, top_k):
                    if ev["type"] == "step":
                        steps.append(step_line(ev))
                        st.write(steps[-1])
                    elif ev["type"] == "final":
                        final = ev
                status.update(label=f"검색 {len(steps)}회", state="complete", expanded=False)
        except anthropic.APIError as e:
            st.error(f"답변 생성 중 오류가 발생했습니다: {type(e).__name__}")
        if final:
            answer, sources = final["answer"], final["citations"]
            st.markdown(answer)
            if sources:
                with st.expander(f"답변에 쓴 근거 {len(sources)}개"):
                    render_sources(sources)
            st.session_state.messages.append(
                {"id": uuid.uuid4().hex, "role": "assistant", "content": answer, "sources": sources, "steps": steps}
            )
