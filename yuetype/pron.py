"""Pronunciation check: recognise the Jyutping a learner actually said and compare it to the target."""
import sys
from pathlib import Path

import numpy as np

VENDOR = Path(__file__).resolve().parent.parent / "vendor" / "wav2vec2bert-jyutping"
MODEL_ID = "hon9kon9ize/wav2vec2bert-jyutping"
SR = 16_000


class Recognizer:
    def __init__(self):
        import torch
        from transformers import SeamlessM4TFeatureExtractor, Wav2Vec2BertProcessor, Wav2Vec2CTCTokenizer

        sys.path.insert(0, str(VENDOR))
        from model import Wav2Vec2BertForCantonese  # from the vendored upstream repo

        self.torch = torch
        tok = Wav2Vec2CTCTokenizer(str(VENDOR / "vocab.json"), unk_token="[UNK]", pad_token="[PAD]", word_delimiter_token="|")
        self.tone_tok = Wav2Vec2CTCTokenizer(
            str(VENDOR / "tone_vocab.json"), unk_token="[UNK]", pad_token="[PAD]", word_delimiter_token="|"
        )
        fe = SeamlessM4TFeatureExtractor.from_pretrained(MODEL_ID)
        self.processor = Wav2Vec2BertProcessor(feature_extractor=fe, tokenizer=tok)
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.model = (
            Wav2Vec2BertForCantonese.from_pretrained(
                MODEL_ID,
                add_adapter=True,
                mask_time_prob=0.0,
                layerdrop=0.0,
                pad_token_id=tok.pad_token_id,
                vocab_size=len(tok),
            )
            .eval()
            .to(self.device)
        )

    def recognize(self, audio: np.ndarray) -> list[str]:
        """audio: mono float32 at 16 kHz -> list of Jyutping syllables, e.g. ['ngo5', 'dei6']."""
        feats = self.processor(audio, return_tensors="pt", sampling_rate=SR).input_features
        with self.torch.no_grad():
            out, _, _ = self.model.inference(
                input_features=feats.to(self.device), processor=self.processor, tone_tokenizer=self.tone_tok
            )
        return [s for s in out.split() if s]


def load_wav(path) -> np.ndarray:
    import librosa

    audio, _ = librosa.load(path, sr=SR, mono=True)
    return audio
