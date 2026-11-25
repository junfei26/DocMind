"""嵌入模型封装：fastembed（ONNX Runtime，无 torch）+ 进程内单例（§7.6）。"""

from .encoder import Encoder, get_encoder

__all__ = ["Encoder", "get_encoder"]
