"""공용 설정. 키는 .env에서만 읽는다 (코드에 하드코딩 금지)."""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# 프로젝트 .env(공공데이터 키) + 상위 폴더 .env(Anthropic 키) 모두 로드
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

DB_PATH = BASE_DIR / "rag.db"
# 서버리스(Vercel)는 /tmp 만 쓰기 가능. 첫 요청 때 모델을 여기로 받는다.
MODEL_CACHE = Path("/tmp/fastembed_cache") if os.environ.get("VERCEL") else BASE_DIR / ".model_cache"

# 임베딩: torch 없이 ONNX로 도는 가벼운 다국어 모델 (한국어 지원)
EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# 답변 LLM
CLAUDE_MODEL = "claude-sonnet-5-5"

# 공공데이터포털: 통일부 보도자료 조회 서비스
API_URL = "https://apis.data.go.kr/1250000/nesdta/getNesdta2"

# 청킹
CHUNK_SIZE = 400
CHUNK_OVERLAP = 60

# 수집 건수 / 검색 개수
DOC_COUNT = 40
DEFAULT_TOP_K = 4

# 복지·지원금 찾기 (welfare/)
WELFARE_DB_PATH = BASE_DIR / "welfare.db"
WELFARE_RAW_DIR = BASE_DIR / "data" / "raw"
WELFARE_API_BASE = "https://apis.data.go.kr/B554287/LocalGovernmentWelfareInformations"


def data_go_kr_key() -> str:
    """공공데이터포털 키(Encoding 형태로 저장됨)를 디코딩해서 돌려준다."""
    from urllib.parse import unquote

    raw = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not raw:
        raise RuntimeError("DATA_GO_KR_KEY 가 .env 에 없습니다.")
    return unquote(raw)
