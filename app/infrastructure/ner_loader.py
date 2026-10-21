"""NER 模型与规则资源的加载和进程内缓存。"""

from __future__ import annotations

import os
import pickle
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, List

import torch
from transformers import BertTokenizer

import ner
from app.core.exceptions import ModelLoadError
from config import settings


@dataclass(frozen=True)
class NerResources:
    tokenizer: BertTokenizer
    model: Any
    idx2tag: List[str]
    rule: Any
    tfidf_alignment: Any
    device: torch.device


@lru_cache(maxsize=4)
def load_ner_resources(checkpoint: str) -> NerResources:
    """加载一次 NER 资源；Streamlit、API 和测评共享同一份模型实例。"""

    try:
        device = torch.device("cuda") if torch.cuda.is_available() else torch.device("cpu")
        with open(os.path.join(settings.TMP_DIR, "tag2idx.npy"), "rb") as handle:
            tag2idx = pickle.load(handle)
        idx2tag = list(tag2idx)
        rule = ner.rule_find()
        tfidf = ner.tfidf_alignment()
        tokenizer = BertTokenizer.from_pretrained(settings.NER_MODEL_NAME)
        model = ner.Bert_Model(
            settings.NER_MODEL_NAME,
            hidden_size=128,
            tag_num=len(tag2idx),
            bi=True,
            load_pretrained=False,
        )
        model.load_state_dict(
            torch.load(
                os.path.join(settings.MODEL_DIR, f"{checkpoint}.pt"),
                map_location="cpu",
                weights_only=True,
            )
        )
        model = model.to(device)
        model.eval()
        return NerResources(tokenizer, model, idx2tag, rule, tfidf, device)
    except Exception as exc:
        raise ModelLoadError(f"NER 模型加载失败：{exc}") from exc

