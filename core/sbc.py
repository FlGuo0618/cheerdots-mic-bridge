"""Cheerdots 2 自定义 SBC 解码器（10 blocks / 8 subbands / mono / bitpool 12 / 16 kHz）。

为什么不用现成库：标准 SBC 的 block 数只能是 4/8/12/16，这只鼠标用的是 10，
ffmpeg 的 sbc 解码器按帧头算长度会直接错位。这里移植 FFmpeg 的 sbcdec 定点算法，
把 block 数改成 10。

帧结构（23 字节 = 补回的 3 字节头 9c 11 0c + 设备发来的 20 字节）：
  bit  0..31  帧头（含 CRC）
  bit 32..63  8 个 4bit 比例因子
  之后        10 个 block × 8 个子带的量化样本，位宽由位分配算法决定
每帧输出 80 个采样（16 kHz → 5 ms）。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from ._sbc_tables import PROTO_8_80M0, PROTO_8_80M1, SYNMATRIX8

BLOCKS = 10
SUBBANDS = 8
BITPOOL = 12
EXTRA_BITS = 2
HEADER = bytes.fromhex("9c110c")

# 16 kHz 对应的 loudness 偏置（A2DP 附录 B）
SF_OFFSET8 = (-2, 0, 0, 0, 0, 0, 0, 1)

_SYN = np.array(SYNMATRIX8, dtype=np.int64)  # (16, 8)
_M0 = np.array(PROTO_8_80M0, dtype=np.int64)
_M1 = np.array(PROTO_8_80M1, dtype=np.int64)


def crc8_sbc(data: bytes, init: int = 0x0F) -> int:
    crc = init
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1D) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def calc_bits(scale_factors: Sequence[int], bitpool: int = BITPOOL) -> list[int]:
    """位分配。allocation=SNR 时直接按比例因子分配；LOUDNESS 按响度。"""
    bitneed = []
    for sb, sf in enumerate(scale_factors):
        if sf == 0:
            bitneed.append(-5)
        else:
            loud = sf - SF_OFFSET8[sb]
            bitneed.append(loud // 2 if loud > 0 else loud)

    max_bitneed = max(bitneed) if bitneed else 0
    bitcount = 0
    slicecount = 0
    bitslice = max_bitneed + 1
    while True:
        bitslice -= 1
        bitcount += slicecount
        slicecount = 0
        for bn in bitneed:
            if bitslice + 1 < bn < bitslice + 16:
                slicecount += 1
            elif bn == bitslice + 1:
                slicecount += 2
        if not (bitcount + slicecount < bitpool):
            break

    if bitcount + slicecount == bitpool:
        bitcount += slicecount
        bitslice -= 1

    bits = []
    for bn in bitneed:
        if bn < bitslice + 2:
            bits.append(0)
        else:
            bits.append(min(bn - bitslice, 16))

    sb = 0
    while bitcount < bitpool and sb < SUBBANDS:
        if 2 <= bits[sb] < 16:
            bits[sb] += 1
            bitcount += 1
        elif bitneed[sb] == bitslice + 1 and bitpool > bitcount + 1:
            bits[sb] = 2
            bitcount += 2
        sb += 1

    sb = 0
    while bitcount < bitpool and sb < SUBBANDS:
        if bits[sb] < 16:
            bits[sb] += 1
            bitcount += 1
        sb += 1

    return bits


class SBCCheerdots:
    def __init__(self) -> None:
        self.v = [0] * 170
        self.offset = [10 * i + 10 for i in range(16)]
        self.frames = 0
        self.crc_ok = 0
        self.crc_bad = 0
        self.last_bits: list[int] = []

    def reset(self) -> None:
        self.v = [0] * 170
        self.offset = [10 * i + 10 for i in range(16)]

    def decode(self, payload: bytes) -> np.ndarray:
        """payload: BLE 20 字节。返回 float32 单声道 16k（80 个采样，可能全 0）。"""
        frame = HEADER + bytes(payload)
        if len(frame) < 23:
            frame = frame + bytes(23 - len(frame))
        frame = frame[:23]
        total_bits = len(frame) * 8
        value = int.from_bytes(frame, "big")

        # 从高位起按 consumed 位偏移读取
        def read(pos: int, nbits: int) -> int:
            if nbits == 0:
                return 0
            shift = total_bits - (pos + nbits)
            if shift < 0:
                raise ValueError("read past end")
            return (value >> shift) & ((1 << nbits) - 1)

        consumed = 32
        scale_factors = [read(consumed + 4 * i, 4) for i in range(SUBBANDS)]
        consumed += 4 * SUBBANDS

        # CRC 只覆盖帧头 1、2 字节 + 比例因子
        crc_bytes = bytes([frame[1], frame[2]])
        packed = 0
        for sf in scale_factors:
            packed = (packed << 4) | sf
        crc_bytes += packed.to_bytes(SUBBANDS // 2, "big")
        if crc8_sbc(crc_bytes) == frame[3]:
            self.crc_ok += 1
        else:
            self.crc_bad += 1

        bits = calc_bits(scale_factors)
        self.last_bits = bits
        levels = [(1 << b) - 1 for b in bits]

        sb_sample = np.zeros((BLOCKS, SUBBANDS), dtype=np.int64)
        try:
            for blk in range(BLOCKS):
                for sb in range(SUBBANDS):
                    n = bits[sb]
                    if n == 0:
                        continue
                    raw = read(consumed, n)
                    consumed += n
                    shift = scale_factors[sb] + 1 + EXTRA_BITS
                    lv = levels[sb]
                    sb_sample[blk, sb] = ((((raw << 1) | 1) << shift) // lv) - (1 << shift)
        except ValueError:
            return np.zeros(BLOCKS * 8, dtype=np.float32)

        self.frames += 1
        return self._synthesize(sb_sample)

    def _synthesize(self, sb_sample: np.ndarray) -> np.ndarray:
        out = np.zeros(BLOCKS * 8, dtype=np.float32)
        v = self.v
        offset = self.offset
        for blk in range(BLOCKS):
            s = sb_sample[blk]
            for i in range(16):
                offset[i] -= 1
                if offset[i] < 0:
                    offset[i] = 159
                    v[160:169] = v[0:9]
                v[offset[i]] = int(_SYN[i] @ s) >> 15

            for i in range(8):
                k = (i + 8) & 0xF
                idx = 5 * i
                oi = offset[i]
                ok = offset[k]
                acc = (
                    v[oi + 0] * _M0[idx + 0]
                    + v[ok + 1] * _M1[idx + 0]
                    + v[oi + 2] * _M0[idx + 1]
                    + v[ok + 3] * _M1[idx + 1]
                    + v[oi + 4] * _M0[idx + 2]
                    + v[ok + 5] * _M1[idx + 2]
                    + v[oi + 6] * _M0[idx + 3]
                    + v[ok + 7] * _M1[idx + 3]
                    + v[oi + 8] * _M0[idx + 4]
                    + v[ok + 9] * _M1[idx + 4]
                )
                out[blk * 8 + i] = float(np.int16(np.clip(int(acc) >> 15, -32768, 32767))) / 32768.0
        return out
