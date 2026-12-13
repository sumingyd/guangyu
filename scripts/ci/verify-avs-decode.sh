#!/usr/bin/env bash
# 用构建出来的 ffmpeg 做 AVS/CAVS 真实解码验证。
#
# 用法: verify-avs-decode.sh <ffmpeg 可执行文件所在目录> <样片目录>
#
# 只看文件是否存在、符号表里有没有字符串都不算验证：
# 这里必须真的把码流解成帧，任何一步失败都返回非零退出码。
#
# 覆盖：
#   CAVS(AVS1-P16 广电 profile)  cavs-guangdian-cif.avs / cavs-avsplus-testcard.ts
#   AVS2                        avs2-854x480.mkv（libdavs2）
#   AVS3                        avs3-city.ts（libuavs3d）

set -euo pipefail

BIN_DIR="${1:?用法: $0 <ffmpeg 可执行文件所在目录> <样片目录>}"
SAMPLE_DIR="${2:?用法: $0 <ffmpeg 可执行文件所在目录> <样片目录>}"
FFMPEG="$BIN_DIR/ffmpeg"

fail() {
    echo "错误: $*" >&2
    exit 1
}

[ -x "$FFMPEG" ] || fail "找不到可执行的 ffmpeg: $FFMPEG（构建时是否误加了 --disable-programs？）"

echo "=== ffmpeg 版本 ==="
"$FFMPEG" -hide_banner -version | head -2

echo "=== 解码器列表检查 ==="
DECODERS="$("$FFMPEG" -hide_banner -decoders 2>/dev/null)" || fail "ffmpeg -decoders 执行失败"
for name in cavs libdavs2 libuavs3d; do
    echo "$DECODERS" | awk -v n="$name" '$1 ~ /^V/ && $2 == n { found = 1 } END { exit(found ? 0 : 1) }' \
        || fail "解码器列表缺少 $name"
    echo "  找到解码器: $name"
done
# CAVS 解码器必须带 P16（广电 profile）支持，否则说明 pin 到了旧 FFmpeg
echo "$DECODERS" | awk '$1 ~ /^V/ && $2 == "cavs"' | grep -q "P16" \
    || fail "cavs 解码器不支持 AVS1-P16（广电 profile）"
echo "  cavs 解码器包含 AVS1-P16（广电 profile）"

decode_check() {
    local label="$1" file="$2" expect_codec="$3" min_frames="$4"
    local log rc frames

    [ -f "$file" ] || fail "缺少样片: $file（先运行 fetch-avs-test-samples.sh）"

    set +e
    log="$("$FFMPEG" -hide_banner -nostdin -v verbose -i "$file" \
        -map 0:v:0 -f null - 2>&1)"
    rc=$?
    set -e

    [ "$rc" -eq 0 ] || fail "$label 解码失败（退出码 $rc）:
$log"

    echo "$log" | grep -q "Video: $expect_codec" \
        || fail "$label 没有被识别为 $expect_codec:
$log"
    if echo "$log" | grep -qi "Could not open codec"; then
        fail "$label 打不开解码器:
$log"
    fi
    if echo "$log" | grep -qiE "error while decoding|Invalid data found"; then
        fail "$label 解码过程报错:
$log"
    fi

    frames="$(echo "$log" | tr '\r' '\n' | sed -n 's/.*frame= *\([0-9]\{1,\}\).*/\1/p' | tail -1)"
    [ -n "$frames" ] || fail "$label 没有输出解码帧数"
    [ "$frames" -ge "$min_frames" ] || fail "$label 解出帧数过少: $frames < $min_frames"

    echo "  通过: $label decoder=$expect_codec frames=$frames"
    echo "$log" | tr '\r' '\n' | grep "Stream #0:0" | head -2 | sed 's/^/    /'
}

echo "=== 真实解码 ==="
# guangdian-aec-cif.avs 是 FFmpeg FATE 里的 AEC 专项短样片（4 帧），
# avsplus-1080i-testcard.ts 是循环测试图（5 帧），按样片实际长度给下限，
# 其余样片要求至少 10 帧
decode_check "CAVS(AVS1-P16) 基本流" "$SAMPLE_DIR/cavs-guangdian-cif.avs" "cavs" 4
decode_check "CAVS(AVS1-P16) MPEG-TS" "$SAMPLE_DIR/cavs-avsplus-testcard.ts" "cavs" 5
decode_check "AVS2 (libdavs2)" "$SAMPLE_DIR/avs2-854x480.mkv" "avs2" 10
decode_check "AVS3 (libuavs3d)" "$SAMPLE_DIR/avs3-city.ts" "avs3" 10

echo "全部样片解码通过"
