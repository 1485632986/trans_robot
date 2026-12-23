"""bot_driver 底盘串口协议与安全失效状态机包。"""

from .serial_protocol import (
    MAX_FRAME_BYTES,
    PROTOCOL_VERSION,
    SEQ_MODULO,
    BoundedLineParser,
    McuSafetyController,
    SerialFrame,
    encode_frame,
    seq_compare,
)

__all__ = [
    "MAX_FRAME_BYTES",
    "PROTOCOL_VERSION",
    "SEQ_MODULO",
    "BoundedLineParser",
    "McuSafetyController",
    "SerialFrame",
    "encode_frame",
    "seq_compare",
]
