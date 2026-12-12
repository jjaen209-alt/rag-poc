"""빌드 단계에서 임베딩 모델을 .model_cache 에 미리 받아 둔다 (재시작마다 재다운로드 방지)."""

from fastembed import TextEmbedding

import config

TextEmbedding(model_name=config.EMBED_MODEL, cache_dir=str(config.MODEL_CACHE))
print("model cached at", config.MODEL_CACHE)
