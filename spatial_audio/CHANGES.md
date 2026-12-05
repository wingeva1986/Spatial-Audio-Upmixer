# Spatial Audio Upmixer — 交付电平修复（完整文件）

对应仓库：Thibault-Savenkoff/Spatial-Audio-Upmixer（master）
共 6 个文件改动，新增 302 行，删除 30 行。以下文件均为**改后完整版**，直接覆盖同名路径即可。

```
spatial_audio/config.py      响度参数、LFE 校准、overlap、backing 路由
spatial_audio/separator.py   RoFormer overlap=8 + stem 电平最小二乘回归
spatial_audio/loudness.py    新增：BS.1770 / EBU R128 测量 + 交付归一
spatial_audio/mixer.py       去掉 soft-clip 与峰值归一，改响度归一 + LFE −10 dB
spatial_audio/encoder.py     5.1 折下同步到同一响度
spatial_audio/analyzer.py    不再逐曲改峰值目标
tools/check_levels.py        新增：交付文件电平自检脚本
```

## 安装

压缩包按仓库根目录结构打包，两种方式任选：

```bash
# 方式 A：覆盖（推荐，解压到你的仓库根目录）
unzip spatial-audio-upmixer-level-fix.zip -d /path/to/Spatial-Audio-Upmixer

# 方式 B：打补丁
cd /path/to/Spatial-Audio-Upmixer
git apply spatial-audio-upmixer-level-fix.patch
```

`loudness.py` 与 `tools/` 是新增文件，不影响 `requirements.txt`（只用到已有的 numpy / soundfile / FFmpeg）。

## 修的是什么

| # | 原行为 | 后果 | 现在 |
|---|---|---|---|
| 1 | `soft_clip(0.95)` + 全曲**峰值**归一化 | 增益由全曲最尖一个采样决定；响段落被 tanh 压平，段落间电平比例被改写；不同曲目之间响度差 6–8 dB | 单一常数增益归一化到 **−18 LUFS**，真峰值 ≤ −1 dBTP |
| 2 | LFE = bass×0.8 + kick×0.6，无 LFE 校准 | 峰值被低频独占，整曲被压低；播放端 LFE +10 dB 又过厚 | LFE 通道整轨 **−10 dB** 校准，且 LFE 不参与 LUFS 计权 |
| 3 | audio-separator 对每个 stem 单独 `normalize(max_peak=1.0)` | 各 stem 被不同系数缩放 → 相加不再等于原曲，固定路由增益下“某乐器一进来就跳一下” | 分离后做**最小二乘增益回归**，使 Σ(gᵢ·stemᵢ) ≈ 原曲；主唱/和声共用同一系数以保比例 |
| 4 | RoFormer `overlap=2`，并把 karaoke 模型 segment 从 ~11 s 压到 2.6 s | 块估计不一致，块边界呈周期性电平起伏（约 1.3 s / 2.5 s 一次） | `overlap=8`（模型 YAML 默认），取消 segment 覆盖 |
| 5 | backing 以 0.50 回灌 FL/FR，且带 8 ms 延迟 | 主唱泄漏与本体梳状叠加，人声“一段实一段虚” | `backing_front_bleed 0.18`、`backing_height_gain 0.12`、`backing_delay_ms 0` |
| 6 | 5.1 折下重新做一次峰值归一 | 同一首歌的 5.1 与 7.1.4 是两个响度 | 5.1 也归一到同一 LUFS |

## 预期日志

```
  Stem gain fit: residual  -7.3 dB → -240.0 dB
    vocals+backing   ×1.000 (+0.0 dB)
    drums            ×1.667 (+4.4 dB)
    bass             ×0.667 (-3.5 dB)
  Loudness: -13.7 LUFS / -8.6 dBTP → -4.3 dB (target -18.0 LUFS)
```

`residual` 是「几路 stem 相加 vs 原曲」的重构误差，修完应在 −15 dB 以下。

## 三个取舍

1. `ROFORMER_OVERLAP=8` 会让分离慢 3–4 倍。16 GB Mac 若爆内存，把
   `ROFORMER_SEGMENT_SIZE` 设为 `{"mel_band_roformer_karaoke_becruily.ckpt": 512}`，不要回到 256。
2. `lfe_trim_db=-10` 按校准过的 7.1.4 系统（LFE +10 dB）设定。播放端不加重放增益时改为 `0`。
3. backing 变薄是修掉梳状叠加的必然结果。想更贴脸用 `--set backing_front_bleed=0.25`，别回到 0.5。

## 自检

```bash
python main.py song.wav --save-wav
python tools/check_levels.py song_spatial_714_wav_master.wav
```

`check_levels.py` 会打印整轨 LUFS / 真峰值 / 各声道峰值与逐秒 RMS，
用来确认：整轨落点 −18 LUFS、没有周期性起伏、峰值不再集中在 LFE。

## 回退

```bash
git apply -R spatial-audio-upmixer-level-fix.patch
```
