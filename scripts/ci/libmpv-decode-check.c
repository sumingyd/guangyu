/*
 * libmpv 真实解码检查（仅 CI 使用，不随产物发布）。
 *
 * 用法: libmpv-decode-check <样片路径> <期望的 codec 关键字> [最多解码帧数，默认 30]
 *
 * 用构建出来的 libmpv 加载样片，视频/音频输出都走 null，解出若干帧后结束。
 * 只有真的解出画面（拿到 video-codec、宽高，且 codec 匹配）才算通过，
 * 避免用 strings 之类的静态检查冒充解码验证。
 */

#include <mpv/client.h>

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static void fail(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "错误: ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
    exit(1);
}

static char *get_str(mpv_handle *ctx, const char *name)
{
    char *value = mpv_get_property_string(ctx, name);
    if (!value)
        return NULL;
    if (!value[0]) {
        mpv_free(value);
        return NULL;
    }
    return value; /* 调用方用 mpv_free 释放 */
}

static void str_lower(char *dst, const char *src, size_t size)
{
    size_t i;
    for (i = 0; src[i] && i + 1 < size; i++) {
        char c = src[i];
        if (c >= 'A' && c <= 'Z')
            c = (char)(c - 'A' + 'a');
        dst[i] = c;
    }
    dst[i] = '\0';
}

static int contains_ci(const char *haystack, const char *needle)
{
    char h[512], n[128];
    str_lower(h, haystack, sizeof(h));
    str_lower(n, needle, sizeof(n));
    return strstr(h, n) != NULL;
}

int main(int argc, char **argv)
{
    const char *path, *expect;
    int max_frames = 30;
    char frames_opt[16];
    mpv_handle *ctx;
    char *codec = NULL;
    char *short_codec = NULL;
    char *decoder = NULL;
    int64_t width = 0, height = 0;
    int finished = 0;
    time_t deadline;
    int rc = 0;

    if (argc < 3) {
        fprintf(stderr, "用法: %s <样片路径> <期望的 codec 关键字> [最多解码帧数]\n", argv[0]);
        return 2;
    }
    path = argv[1];
    expect = argv[2];
    if (argc > 3)
        max_frames = atoi(argv[3]);

    ctx = mpv_create();
    if (!ctx)
        fail("mpv_create 失败");

#define SET_OPT(key, value)                                              \
    do {                                                                 \
        if (mpv_set_option_string(ctx, key, value) < 0)                  \
            fail("设置选项失败: %s=%s", key, value);                     \
    } while (0)

    SET_OPT("vo", "null");
    SET_OPT("ao", "null");
    SET_OPT("audio", "no");
    SET_OPT("idle", "yes");
    SET_OPT("terminal", "no");
    SET_OPT("msg-level", "all=no");
    SET_OPT("untimed", "yes");
    snprintf(frames_opt, sizeof(frames_opt), "%d", max_frames);
    SET_OPT("frames", frames_opt);
#undef SET_OPT

    if (mpv_initialize(ctx) < 0)
        fail("mpv_initialize 失败");

    {
        const char *cmd[] = { "loadfile", path, NULL };
        if (mpv_command(ctx, cmd) < 0)
            fail("loadfile 失败: %s", path);
    }

    deadline = time(NULL) + 300;
    while (time(NULL) < deadline) {
        mpv_event *event = mpv_wait_event(ctx, 1.0);

        if (!codec)
            codec = get_str(ctx, "video-codec");
        if (width <= 0 && mpv_get_property(ctx, "width", MPV_FORMAT_INT64, &width) < 0)
            width = 0;
        if (height <= 0 && mpv_get_property(ctx, "height", MPV_FORMAT_INT64, &height) < 0)
            height = 0;
        if (!decoder)
            decoder = get_str(ctx, "track-list/0/decoder-desc");
        if (!short_codec)
            short_codec = get_str(ctx, "track-list/0/codec");

        if (event->event_id == MPV_EVENT_END_FILE) {
            mpv_event_end_file *end = (mpv_event_end_file *)event->data;
            if (end->reason == MPV_END_FILE_REASON_ERROR)
                fail("mpv 解码失败: %s", mpv_error_string(end->error));
            finished = 1;
            break;
        }
        if (event->event_id == MPV_EVENT_SHUTDOWN) {
            /* --frames 达到上限时 mpv 会直接退出，此时也视为正常结束 */
            finished = 1;
            break;
        }
    }

    if (!finished)
        fail("等待播放结束超时: %s", path);
    if (!codec)
        codec = get_str(ctx, "video-codec");
    if (!short_codec)
        short_codec = get_str(ctx, "track-list/0/codec");
    if (!codec && !short_codec)
        fail("没有拿到 video-codec，说明没有解出视频: %s", path);
    /* video-codec 是长描述（如 "Chinese AVS ... (AVS1-P2/P16)"），
     * track-list/N/codec 是短名（cavs/avs2/avs3），任意一个匹配即可 */
    if (!(codec && contains_ci(codec, expect)) &&
        !(short_codec && contains_ci(short_codec, expect)))
        fail("codec 不匹配: 期望包含 \"%s\"，实际 \"%s\" / \"%s\"", expect,
             codec ? codec : "(空)", short_codec ? short_codec : "(空)");
    if (width <= 0 || height <= 0)
        fail("没有拿到有效的视频宽高（实际 %lldx%lld）", (long long)width, (long long)height);

    printf("libmpv 解码通过: codec=%s codec_id=%s decoder=%s 分辨率=%lldx%lld 帧数上限=%d\n",
           codec ? codec : "(未知)", short_codec ? short_codec : "(未知)",
           decoder ? decoder : "(未知)",
           (long long)width, (long long)height, max_frames);

    if (codec)
        mpv_free(codec);
    if (short_codec)
        mpv_free(short_codec);
    if (decoder)
        mpv_free(decoder);
    mpv_terminate_destroy(ctx);
    return rc;
}
