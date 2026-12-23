"""程序化声景与交互音效引擎（基于 PyQt5.QtMultimedia + numpy，零外部素材依赖）。

支持 3 种随状态平滑交叉淡入淡出的连续背景声景：
- blackhole : 深沉幽暗的无尽深渊低频嗡鸣与缓慢潮汐起伏
- sphere    : 轻快灵动的水泡/水滴声，随气球体积增大音高与明亮度逐渐变沉闷
- airship   : 轻柔带少许气动噪杂的飞机引擎声，随飞艇体积增大逐渐变低沉浑厚

以及 2 种即时交互音效（直接混入实时流，零卡顿、不抢占设备）：
- click    : 轻快短促的“哒”声
- book_flip: 界面展开时的“翻开书本”纸页刷响、收拢时的“合拢书本”温润拍合声
"""
import math
import os

import numpy as np
from PyQt5.QtCore import QObject, QTimer

SAMPLE_RATE = 44100


def volume_darkness_factor(volume_m3):
    """将囊体体积 (m³) 映射到 [0, 1] 的沉闷因子：小体积轻快清脆，大体积低沉浑厚。"""
    v = max(float(volume_m3 or 10.0), 1.0)
    # 10 m³ -> ~0.0, 500 m³ -> ~0.49, 10000 m³ -> ~0.86, 50000 m³ -> 1.0
    return float(np.clip((math.log10(v) - 1.0) / 3.7, 0.0, 1.0))


def synthesize_click(sample_rate=SAMPLE_RATE):
    """生成轻快短促的“哒”声（~38ms，清脆木质/机械敲击感）。"""
    n = int(sample_rate * 0.038)
    t = np.arange(n, dtype=np.float64) / sample_rate
    # 快速起音 + 指数衰减
    env = np.exp(-t * 105.0) * np.minimum(t / 0.0018, 1.0)
    # 下扫敲击基频（1250 Hz -> 620 Hz）+ 泛音
    freq = 620.0 + 630.0 * np.exp(-t * 180.0)
    phase = 2.0 * math.pi * np.cumsum(freq) / sample_rate
    tone = 0.72 * np.sin(phase) + 0.28 * np.sin(2.3 * phase)
    # 极短瞬态触碰噪声
    rng = np.random.default_rng(1024)
    burst = rng.standard_normal(n) * np.exp(-t * 320.0) * 0.25
    sig = (tone + burst) * env * 0.55
    return sig.astype(np.float32)


def _svf_bandpass_sweep(white, f_curve, q, sample_rate):
    """时变二阶状态变量带通滤波器（平滑扫频，用于逼真纸张翻动刷响）。"""
    n = len(white)
    out = np.empty(n, dtype=np.float64)
    low = 0.0
    band = 0.0
    inv_q = 1.0 / max(q, 0.4)
    two_pi_sr = 2.0 * math.pi / sample_rate
    for i in range(n):
        f = min(0.85, 2.0 * math.sin(min(f_curve[i] * 0.5 * two_pi_sr, 1.25)))
        low += f * band
        high = white[i] - low - inv_q * band
        band += f * high
        out[i] = band
    return out


def synthesize_book_flip(opening=True, sample_rate=SAMPLE_RATE):
    """生成翻开书本（opening=True）与合拢书本（opening=False）的物理建模音效。

    - 翻开书本（~290ms）：干燥细腻的纸页上扫刷响（1300->3500 Hz 带通 + 纸纤维微颤）+ 书页自然摊平的柔和空气流；
    - 合拢书本（~240ms）：快速合拢带风下扫（2600->750 Hz）+ 书页与封面拍合的温润低频闷响（“唰—噗”）。
    """
    if opening:
        dur = 0.29
        n = int(sample_rate * dur)
        t = np.arange(n, dtype=np.float64) / sample_rate
        rng = np.random.default_rng(3101)
        white = rng.standard_normal(n)

        # 1) 纸页起揭与舒展刷响：带通中心频由 1300 Hz 上扫至 3500 Hz，清脆细腻
        f_sweep = 1300.0 + 2200.0 * np.power(t / dur, 0.75)
        paper_crisp = _svf_bandpass_sweep(white, f_sweep, q=1.55, sample_rate=sample_rate)

        # 纸张微纤维起伏纹理（模拟 3-4 层书页边缘轻拂的干燥颗粒感）
        flutter = (
            0.72
            + 0.18 * np.sin(2.0 * math.pi * 34.0 * t + 0.4)
            + 0.10 * np.sin(2.0 * math.pi * 61.0 * t + 1.7)
        )
        env_crisp = (
            np.minimum(t / 0.022, 1.0)
            * np.exp(-np.maximum(t - 0.055, 0.0) * 10.5)
            * np.minimum((dur - t) / 0.045, 1.0)
        )

        # 2) 书页翻过半程带动的柔和中频空气流（550 -> 1150 Hz）
        f_air = 550.0 + 600.0 * (t / dur)
        air_whoosh = _svf_bandpass_sweep(rng.standard_normal(n), f_air, q=0.95, sample_rate=sample_rate)
        env_air = np.sin(math.pi * np.clip(t / dur, 0.0, 1.0)) ** 1.4

        # 3) 书页落平时的极轻柔低频微触感（~185 ms 处）
        t_settle = np.maximum(t - 0.175, 0.0)
        settle_mask = (t >= 0.175).astype(np.float64)
        settle = (
            settle_mask
            * np.sin(2.0 * math.pi * 195.0 * t_settle)
            * np.exp(-t_settle * 46.0)
            * np.minimum(t_settle / 0.006, 1.0)
            * 0.16
        )

        sig = (paper_crisp * env_crisp * flutter * 0.68 + air_whoosh * env_air * 0.34 + settle) * 0.72
        return np.clip(sig, -0.95, 0.95).astype(np.float32)

    # ---- 合拢书本：快速纸页合拢风声 + 书本拍合温润闷响（“唰—噗”）----
    dur = 0.24
    n = int(sample_rate * dur)
    t = np.arange(n, dtype=np.float64) / sample_rate
    rng = np.random.default_rng(6202)

    # 1) 前段纸页快速合拢带风（0 -> 108 ms，中心频 2600 -> 720 Hz 快速下扫）
    f_close = 720.0 + 1880.0 * np.exp(-t * 24.0)
    whoosh = _svf_bandpass_sweep(rng.standard_normal(n), f_close, q=1.25, sample_rate=sample_rate)
    env_whoosh = (
        np.minimum(t / 0.015, 1.0)
        * np.exp(-np.maximum(t - 0.042, 0.0) * 32.0)
        * (t < 0.135).astype(np.float64)
    )

    # 2) 书本拍合温润闷响（t = 92 ms 起）：厚书体低频共振下坠 + 纸堆边缘瞬态拍击
    t_hit = np.maximum(t - 0.092, 0.0)
    hit_mask = (t >= 0.092).astype(np.float64)
    hit_atk = np.minimum(t_hit / 0.0035, 1.0)

    # 书体低频闷响（185 Hz -> 68 Hz）+ 二次纸堆柔和共鸣（315 Hz -> 135 Hz）
    f_body = 68.0 + 117.0 * np.exp(-t_hit * 48.0)
    ph_body = 2.0 * math.pi * np.cumsum(f_body * hit_mask) / sample_rate
    thump_body = np.sin(ph_body) * np.exp(-t_hit * 28.0) * hit_atk * hit_mask

    f_stack = 135.0 + 180.0 * np.exp(-t_hit * 65.0)
    ph_stack = 2.0 * math.pi * np.cumsum(f_stack * hit_mask) / sample_rate
    thump_stack = np.sin(ph_stack) * np.exp(-t_hit * 52.0) * hit_atk * hit_mask

    # 纸页瞬间贴合的短促温润拍击噪声（低通 ~920 Hz）
    slap_raw = _svf_bandpass_sweep(rng.standard_normal(n), np.full(n, 620.0), q=0.75, sample_rate=sample_rate)
    slap = slap_raw * np.exp(-t_hit * 68.0) * hit_atk * hit_mask

    sig = (whoosh * env_whoosh * 0.42 + thump_body * 0.62 + thump_stack * 0.24 + slap * 0.55) * 0.78
    return np.clip(sig, -0.95, 0.95).astype(np.float32)


def synthesize_stone_slide(opening=True, sample_rate=SAMPLE_RATE):
    """兼容别名：转发至翻开/合拢书本音效。"""
    return synthesize_book_flip(opening=opening, sample_rate=sample_rate)


class _ProceduralSynth:
    """连续声景与一次性音效的实时混音合成器（纯 numpy，线程安全由 Qt 主线程驱动）。"""

    def __init__(self, sample_rate=SAMPLE_RATE):
        self.sr = sample_rate
        self.rng = np.random.default_rng(2026)

        self.target_scene = "blackhole"
        self.volume_m3 = 500.0
        self._smooth_dark = volume_darkness_factor(self.volume_m3)

        # 三路场景权重（平滑交叉淡入淡出）
        self.weights = {"blackhole": 1.0, "sphere": 0.0, "airship": 0.0}

        # 连续相位状态（仅保留待机氛围音）
        self._t_global = 0.0
        self._bh_ph = np.zeros(4, dtype=np.float64)
        self._lp_bh = 0.0
        self._lp_bh2 = 0.0

        # 一次性交互音效缓存与播放队列
        self._sfx_click = synthesize_click(sample_rate)
        self._sfx_book_open = synthesize_book_flip(True, sample_rate)
        self._sfx_book_close = synthesize_book_flip(False, sample_rate)
        self._active_sfx = []  # list of [array, pos]

        self.ambient_gain = 0.28
        self.sfx_gain = 0.62

    def trigger_sfx(self, kind):
        arr = {
            "click": self._sfx_click,
            "book_open": self._sfx_book_open,
            "book_close": self._sfx_book_close,
            "stone_open": self._sfx_book_open,
            "stone_close": self._sfx_book_close,
        }.get(kind)
        if arr is not None:
            self._active_sfx.append([arr, 0])

    def _gen_blackhole(self, n):
        """深沉幽暗无尽深渊：纯净超低频引力潮汐和弦 + 极低通暗涌（无刺耳高频杂噪）。"""
        dt = 1.0 / self.sr
        t_local = self._t_global + np.arange(n, dtype=np.float64) * dt
        tide = 0.70 + 0.30 * np.sin(2.0 * math.pi * 0.09 * t_local)
        shimmer = 0.82 + 0.18 * np.sin(2.0 * math.pi * 0.043 * t_local + 1.1)

        freqs = np.array([36.7, 55.0, 73.4, 110.0], dtype=np.float64)
        amps = np.array([0.46, 0.32, 0.16, 0.06], dtype=np.float64)
        drone = np.zeros(n, dtype=np.float64)
        for k in range(4):
            w = 2.0 * math.pi * freqs[k] * dt
            ph = self._bh_ph[k] + np.arange(1, n + 1, dtype=np.float64) * w
            self._bh_ph[k] = float(ph[-1] % (2.0 * math.pi))
            drone += amps[k] * np.sin(ph)

        # 两级级联极低通深渊暗涌（~75 Hz, -12 dB/oct），完全消除沙沙高频
        noise = self.rng.standard_normal(n)
        alpha = 2.0 * math.pi * 75.0 / (2.0 * math.pi * 75.0 + self.sr)
        out_n = np.empty(n, dtype=np.float64)
        s1 = self._lp_bh
        s2 = self._lp_bh2
        for i in range(n):
            s1 += alpha * (noise[i] - s1)
            s2 += alpha * (s1 - s2)
            out_n[i] = s2
        self._lp_bh = s1
        self._lp_bh2 = s2
        return (drone * tide + out_n * 1.35 * shimmer) * 0.46

    def render_chunk(self, n_samples):
        """生成下一块 float32 混音音频（长度 n_samples，范围 [-1, 1]）。"""
        dt = n_samples / self.sr
        target_dark = volume_darkness_factor(self.volume_m3)
        self._smooth_dark += (target_dark - self._smooth_dark) * min(1.0, dt * 3.5)

        step_w = min(1.0, dt * 1.4)
        for key in self.weights:
            tgt = 1.0 if key == self.target_scene else 0.0
            self.weights[key] += (tgt - self.weights[key]) * step_w

        # 仅保留待机氛围音；气球与飞艇模式不播放背景音
        mix = np.zeros(n_samples, dtype=np.float64)
        if self.weights["blackhole"] > 0.004:
            mix += self._gen_blackhole(n_samples) * self.weights["blackhole"]

        mix *= self.ambient_gain

        # 混入一次性交互音效
        if self._active_sfx:
            rem_list = []
            for item in self._active_sfx:
                arr, pos = item
                take = min(n_samples, len(arr) - pos)
                if take > 0:
                    mix[:take] += arr[pos:pos + take] * self.sfx_gain
                    pos += take
                if pos < len(arr):
                    item[1] = pos
                    rem_list.append(item)
            self._active_sfx = rem_list

        self._t_global += dt
        return np.clip(mix, -0.96, 0.96).astype(np.float32)


class AerostatAudioEngine(QObject):
    """基于 QtMultimedia QAudioOutput 的非阻塞实时音频引擎，在无声卡/offscreen 环境静默降级。"""

    def __init__(self, parent=None, enabled=True):
        super().__init__(parent)
        self.synth = _ProceduralSynth(SAMPLE_RATE)
        self._enabled = bool(enabled)
        self._audio_out = None
        self._io_dev = None
        self._timer = None

        # offscreen 测试或明确禁用时不打开系统音频设备
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        self._init_device()

    def _init_device(self):
        try:
            from PyQt5.QtMultimedia import QAudioDeviceInfo, QAudioFormat, QAudioOutput
            fmt = QAudioFormat()
            fmt.setSampleRate(SAMPLE_RATE)
            fmt.setChannelCount(2)
            fmt.setSampleSize(16)
            fmt.setCodec("audio/pcm")
            fmt.setByteOrder(QAudioFormat.LittleEndian)
            fmt.setSampleType(QAudioFormat.SignedInt)

            dev = QAudioDeviceInfo.defaultOutputDevice()
            if dev.isNull():
                return
            if not dev.isFormatSupported(fmt):
                fmt = dev.nearestFormat(fmt)
                if fmt.sampleRate() > 0 and fmt.sampleRate() != self.synth.sr:
                    self.synth = _ProceduralSynth(fmt.sampleRate())

            self._channels = max(1, int(fmt.channelCount()))
            self._sample_size = int(fmt.sampleSize())
            self._is_float = (fmt.sampleType() == QAudioFormat.Float)
            self._bytes_per_frame = self._channels * max(1, self._sample_size // 8)

            self._audio_out = QAudioOutput(dev, fmt, self)
            self._audio_out.setBufferSize(int(self.synth.sr * self._bytes_per_frame * 0.25))  # 250ms 缓冲
            self._audio_out.setVolume(0.85 if self._enabled else 0.0)
            self._io_dev = self._audio_out.start()

            self._timer = QTimer(self)
            self._timer.setInterval(30)
            self._timer.timeout.connect(self._feed)
            self._timer.start()
        except Exception:
            self._audio_out = None
            self._io_dev = None

    def _feed(self):
        if not self._enabled or self._audio_out is None or self._io_dev is None:
            return
        try:
            free_bytes = self._audio_out.bytesFree()
            if free_bytes < self._bytes_per_frame * 64:
                return
            # 每次最多写入 80ms 音频，保持低延迟且不断流
            max_frames = min(free_bytes // self._bytes_per_frame, int(self.synth.sr * 0.08))
            if max_frames <= 0:
                return
            mono = self.synth.render_chunk(max_frames)
            if self._channels > 1:
                # 严格按目标声道数交错封装，杜绝 Windows 声卡声道错位撕裂噪声
                interleaved = np.repeat(mono[:, None], self._channels, axis=1).reshape(-1)
            else:
                interleaved = mono

            if self._is_float and self._sample_size == 32:
                pcm = interleaved.astype("<f4").tobytes()
            elif self._sample_size == 16:
                pcm = (np.clip(interleaved, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            elif self._sample_size == 8:
                pcm = ((np.clip(interleaved, -1.0, 1.0) * 127.0) + 128.0).astype(np.uint8).tobytes()
            else:
                pcm = (np.clip(interleaved, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            self._io_dev.write(pcm)
        except Exception:
            pass

    @property
    def enabled(self):
        return self._enabled

    def set_enabled(self, flag):
        self._enabled = bool(flag)
        if self._audio_out is not None:
            try:
                self._audio_out.setVolume(0.85 if self._enabled else 0.0)
            except Exception:
                pass

    def set_scene(self, scene, volume_m3=None):
        if scene in ("blackhole", "sphere", "airship"):
            self.synth.target_scene = scene
        if volume_m3 is not None:
            self.synth.volume_m3 = max(float(volume_m3), 1.0)

    def set_volume_m3(self, volume_m3):
        if volume_m3 is not None:
            self.synth.volume_m3 = max(float(volume_m3), 1.0)

    def play_click(self):
        if self._enabled:
            self.synth.trigger_sfx("click")

    def play_book_flip(self, opening=True):
        if self._enabled:
            self.synth.trigger_sfx("book_open" if opening else "book_close")

    def play_stone_slide(self, opening=True):
        self.play_book_flip(opening=opening)

    def shutdown(self):
        if self._timer is not None:
            self._timer.stop()
        if self._audio_out is not None:
            try:
                self._audio_out.stop()
            except Exception:
                pass
            self._audio_out = None
            self._io_dev = None
