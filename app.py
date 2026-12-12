import os
import uuid

import anthropic
import streamlit as st
from fastembed import TextEmbedding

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
    for n, h in enumerate(hits, 1):
        with st.container(border=True):
            st.markdown(f"**[{n}] {h['title']}**")
            st.caption(f"작성일 {h['wrt_ymd']} · 유사도 {h['score']:.3f}")
            st.write(h["content"])


st.title("통일부 보도자료 질의응답")
st.caption("공공데이터포털 통일부 보도자료를 청크로 검색하고, 검색된 청크만 근거로 Claude가 답합니다.")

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

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("sources"):
            with st.expander(f"근거 청크 {len(msg['sources'])}개"):
                render_sources(msg["sources"])

if prompt := st.chat_input("보도자료에 대해 질문하세요", submit_mode="disable"):
    st.session_state.messages.append({"id": uuid.uuid4().hex, "role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.status("관련 청크 검색 중", type="step") as status:
            hits = retriever.search(prompt, top_k)
            status.update(label=f"관련 청크 {len(hits)}개 검색 완료", state="complete")
        try:
            answer = st.write_stream(rag.stream_answer(get_client(), prompt, hits))
        except anthropic.APIError as e:
            answer = f"답변 생성 중 오류가 발생했습니다: {e}"
            st.error(answer)
        with st.expander(f"근거 청크 {len(hits)}개"):
            render_sources(hits)

    st.session_state.messages.append(
        {"id": uuid.uuid4().hex, "role": "assistant", "content": answer, "sources": hits}
    )
