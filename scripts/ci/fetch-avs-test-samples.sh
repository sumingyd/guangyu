#!/usr/bin/env bash
# 下载 AVS/CAVS 真实解码验证样片，逐文件校验大小与 SHA256。
#
# 用法: fetch-avs-test-samples.sh <目标目录>
#
# 为什么需要这个脚本：仓库不存放视频样片，CI 每次构建时按固定 URL + 校验和拉取，
# 校验和写死在本文件里，来源被替换或内容被改动时会直接失败，而不是悄悄用错文件。
#
# 样片来源与许可：
#   cavs-guangdian-cif.avs / cavs-avsplus-testcard.ts
#     FFmpeg 官方 FATE 测试样片库 https://fate-suite.ffmpeg.org/cavs/
#     FFmpeg 自己的 fate-cavs-avsplus 测试就用这两个文件，公开下载、专供编解码测试。
#   avs2-854x480.mkv
#     https://gitee.com/zhengtianbo/avs2_avs3_test_video （木兰宽松许可证第 2 版）
#     仓库 README 明确标注为 AVS2/AVS3/CAVS 测试视频，用开源 avs2 编码器生成。
#   avs3-city.ts
#     https://github.com/uavs3/avs3stream （uAVS3e 官方 AVS3-P2 样片库）
#     由 uavs3e 编码，官方提供用于 uavs3d 解码测试。
#
# 这三个来源都允许公开下载并用于解码测试；脚本只下载不重新分发。

set -euo pipefail

DEST="${1:?用法: $0 <目标目录>}"
mkdir -p "$DEST"

file_size() {
    wc -c < "$1" | tr -d ' '
}

# macOS 自带的是 shasum，没有 sha256sum；两种都支持，缺工具时直接失败
sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | cut -d' ' -f1
    else
        echo "错误: 需要 sha256sum 或 shasum 才能校验样片" >&2
        return 1
    fi
}

verify_file() {
    local path="$1" size="$2" sha="$3"
    [ -f "$path" ] || return 1
    [ "$(file_size "$path")" = "$size" ] || return 1
    [ "$(sha256_of "$path")" = "$sha" ] || return 1
}

fetch_one() {
    local name="$1" url="$2" size="$3" sha="$4"
    local out="$DEST/$name"

    if verify_file "$out" "$size" "$sha"; then
        echo "缓存命中: $name"
        return 0
    fi

    echo "下载 $name <- $url"
    rm -f "$out.part"
    if ! curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 20 \
            --max-time 600 -o "$out.part" "$url"; then
        rm -f "$out.part"
        echo "错误: 下载失败 $url" >&2
        return 1
    fi

    local actual_size actual_sha
    actual_size="$(file_size "$out.part")"
    actual_sha="$(sha256_of "$out.part")"
    if [ "$actual_size" != "$size" ] || [ "$actual_sha" != "$sha" ]; then
        rm -f "$out.part"
        echo "错误: $name 校验失败" >&2
        echo "  期望: $size 字节 $sha" >&2
        echo "  实际: $actual_size 字节 $actual_sha" >&2
        return 1
    fi

    mv "$out.part" "$out"
    echo "OK: $name ($size 字节)"
}

fetch_one "cavs-guangdian-cif.avs" \
    "https://fate-suite.ffmpeg.org/cavs/guangdian-aec-cif.avs" \
    "187845" \
    "3bc69747b0d1f6a16e2dd34d8fb7ef6c34b5e0d11bcbfb55610e760e316853e2"

fetch_one "cavs-avsplus-testcard.ts" \
    "https://fate-suite.ffmpeg.org/cavs/avsplus-1080i-testcard.ts" \
    "233684" \
    "d999a97e1e9a6dcb6859c0194741bac180ae0c11102b145f4fd79b2bdb3f5fdf"

fetch_one "avs2-854x480.mkv" \
    "https://gitee.com/zhengtianbo/avs2_avs3_test_video/raw/master/test1_avs2.mkv" \
    "4910715" \
    "fcb1429017508937b257843e14762521b515616e2f2ff4b83ebf30afcd9f7ed2"

fetch_one "avs3-city.ts" \
    "https://raw.githubusercontent.com/uavs3/avs3stream/master/TS/City_1280x720_60_ra/test.ts" \
    "2270100" \
    "265b35090844f4a9bac98611a986a9aca9ab4a1584400c48b808c640c85713cc"

echo "样片就绪: $DEST"
