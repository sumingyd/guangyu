#!/usr/bin/env python3
"""
提取 mpv-android 的 native 库到 jniLibs 目录。

libmpv 来源（2026-10 起，安卓端切换到 AVS 支持版）：
  1. 官方 mpv-android APK（基座）：提供 libc++_shared.so（davs2 为 C++ 编译，
     dlopen 时必需，见 mpv-android-avs README 已知坑）与旧版 libmpv 等基础库；
     x86（仅模拟器用）整套沿用官方库
  2. 本仓库 libmpv-cavs-latest 的 libmpv-cavs-android.tar.gz（覆盖）：带
     CAVS/AVS2/AVS3-P2/AV3A 解码支持的 libmpv.so / libplayer.so / libavcodec.so /
     libdavs2.so / libuavs3d.so / libavs3a_decoder.so 等一套 .so，覆盖
     arm64-v8a / armeabi-v7a / x86_64。
     libplayer.so（MPVLib 的 JNI 层）必须来自这里：官方 APK 那份是按 FFmpeg 8
     编的，需要 av_jni_set_java_vm@LIBAVCODEC_62 / sws_scale@LIBSWSCALE_9，
     用 FFmpeg 9 的库加载会报 UnsatisfiedLinkError，播放器初始化直接失败
  3. assets/model.bin：AV3A(Audio Vivid) 解码器运行时模型。
     libavs3a_decoder 内部会 fopen("model.bin")，找不到会初始化失败；
     由 IptvApplication 启动时从 APK assets 拷贝到 filesDir 供其读取

CI 下载 URL:
  https://github.com/mpv-android/mpv-android/releases/download/2026-04-25/app-default-{arch}-release.apk
  https://github.com/sumingyd/guangyu/releases/download/libmpv-cavs-latest/libmpv-cavs-android.tar.gz

注意：下载文件先写入 .part 临时文件并做完整性校验，校验通过后才原子替换；
提取过程也先写临时目录，成功后再原子移动到 jniLibs，避免中断后留下
"半新半旧" 的 native 库导致后续 Gradle 打包出损坏产物。
"""
import os
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ANDROID_DIR = os.path.dirname(os.path.abspath(__file__))
OFFICIAL_BASE_URL = "https://github.com/mpv-android/mpv-android/releases/download/2026-04-25"
# CAVS/AVS 支持版 libmpv 由本仓库的 build-libmpv-android.yml 构建并发布，
# 升级时 bump 标签即可
AVS_RELEASE_TAG = "libmpv-cavs-latest"
AVS_BASE_URL = "https://github.com/sumingyd/guangyu/releases/download"
AVS_ASSET = "libmpv-cavs-android.tar.gz"

# 官方 APK 覆盖全部 4 种架构（x86 系仅供模拟器）
ARCHS = ["arm64-v8a", "armeabi-v7a", "x86_64", "x86"]
# CAVS/AVS 版库覆盖三个 ABI
AVS_ARCHS = ["arm64-v8a", "armeabi-v7a", "x86_64"]

JNILIBS_DIR = os.path.join(ANDROID_DIR, "app", "src", "main", "jniLibs")
ASSETS_DIR = os.path.join(ANDROID_DIR, "app", "src", "main", "assets")
SHADERS_DIR = os.path.join(ASSETS_DIR, "shaders")


def _validate_archive(path):
    """轻量校验归档文件是否完整可读（能打开并读到条目即视为有效）。"""
    try:
        if path.endswith(".apk") or path.endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return len(z.infolist()) > 0
        with tarfile.open(path, "r:gz") as t:
            return t.next() is not None
    except Exception:
        return False


def download_file(url, dest):
    """下载文件到指定路径；校验通过才落盘，损坏缓存会被自动重建。"""
    if os.path.exists(dest):
        if _validate_archive(dest):
            print(f"  使用已下载缓存: {os.path.basename(dest)}")
            return dest
        print(f"  缓存损坏，重新下载: {os.path.basename(dest)}")
        os.remove(dest)

    part = dest + ".part"
    for attempt in (1, 2):
        print(f"  下载: {url} (第 {attempt} 次)")
        try:
            urllib.request.urlretrieve(url, part)
            if not _validate_archive(part):
                raise ValueError("下载内容校验失败（可能被截断或返回了错误页面）")
            os.replace(part, dest)
            size_mb = os.path.getsize(dest) / (1024 * 1024)
            print(f"  下载完成: {size_mb:.1f} MB")
            return dest
        except Exception as e:
            print(f"  下载失败: {e}")
            if os.path.exists(part):
                os.remove(part)
    return None


def download_apk(arch):
    """下载指定架构的官方 mpv-android APK"""
    apk_name = f"mpv-{arch}.apk"
    apk_path = os.path.join(ANDROID_DIR, apk_name)
    print(f"[{arch}] 官方 mpv-android 基座库")
    return download_file(f"{OFFICIAL_BASE_URL}/app-default-{arch}-release.apk", apk_path)


def extract_apk_so(apk_path, arch):
    """从 APK 中提取 .so 文件到 jniLibs/{arch}/（先写临时目录再整体替换）"""
    if not apk_path or not os.path.exists(apk_path):
        print(f"[{arch}] APK 不存在，跳过")
        return False

    target_dir = os.path.join(JNILIBS_DIR, arch)
    staging = tempfile.mkdtemp(prefix=f"jni-{arch}-", dir=ANDROID_DIR)
    try:
        with zipfile.ZipFile(apk_path, 'r') as z:
            # APK 中的 .so 路径: lib/{arch}/*.so
            prefix = f"lib/{arch}/"
            so_files = [n for n in z.namelist() if n.startswith(prefix) and n.endswith('.so')]
            if not so_files:
                print(f"[{arch}] APK 中未找到 {prefix}*.so")
                return False

            for name in so_files:
                filename = os.path.basename(name)
                staged_path = os.path.join(staging, filename)
                with z.open(name) as src, open(staged_path, 'wb') as dst:
                    shutil.copyfileobj(src, dst)

        os.makedirs(target_dir, exist_ok=True)
        for filename in sorted(os.listdir(staging)):
            os.replace(os.path.join(staging, filename), os.path.join(target_dir, filename))
            size_kb = os.path.getsize(os.path.join(target_dir, filename)) / 1024
            print(f"[{arch}] 提取: {filename} ({size_kb:.0f} KB)")
        return True
    except Exception as e:
        print(f"[{arch}] 提取失败: {e}")
        return False
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def extract_avs_libs():
    """下载 CAVS/AVS 支持版 libmpv 并覆盖三个 ABI 的解码库，同时提取 model.bin"""
    tar_path = os.path.join(ANDROID_DIR, AVS_ASSET)
    downloaded = download_file(f"{AVS_BASE_URL}/{AVS_RELEASE_TAG}/{AVS_ASSET}", tar_path)
    if not downloaded:
        return False

    staging = tempfile.mkdtemp(prefix="avs-", dir=ANDROID_DIR)
    try:
        with tarfile.open(tar_path, 'r:gz') as t:
            members = t.getmembers()

            # 第一阶段：先把所有需要的内容解到临时目录，任一缺失则整体放弃，
            # 避免出现 arm64 已覆盖、arm32 仍旧版（或 model.bin 缺失）的半成品状态。
            plan = []
            for arch in AVS_ARCHS:
                prefix = f"jniLibs/{arch}/"
                arch_members = [
                    m for m in members
                    if m.isfile() and m.name.startswith(prefix) and m.name.endswith('.so')
                ]
                if not arch_members:
                    print(f"[{arch}] AVS 包中未找到 {prefix}*.so")
                    return False
                # libplayer.so 必须由 AVS 包提供：官方 APK 那份按旧 FFmpeg 编译，
                # 与包内 FFmpeg 的符号版本对不上，混用会让播放器在设备上直接加载失败
                if not any(os.path.basename(m.name) == "libplayer.so" for m in arch_members):
                    print(f"[{arch}] AVS 包中缺少 libplayer.so：请先重跑 build-libmpv-android.yml 生成新版 assets")
                    return False
                arch_staging = os.path.join(staging, arch)
                os.makedirs(arch_staging, exist_ok=True)
                for m in arch_members:
                    filename = os.path.basename(m.name)
                    staged_path = os.path.join(arch_staging, filename)
                    with t.extractfile(m) as src, open(staged_path, 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    plan.append((staged_path, os.path.join(JNILIBS_DIR, arch, filename)))

            model_member = next((m for m in members if m.isfile() and m.name == "assets/model.bin"), None)
            if model_member is None:
                print("[assets] AVS 包中未找到 model.bin")
                return False
            model_staged = os.path.join(staging, "model.bin")
            with t.extractfile(model_member) as src, open(model_staged, 'wb') as dst:
                shutil.copyfileobj(src, dst)
            plan.append((model_staged, os.path.join(ASSETS_DIR, "model.bin")))

        # 第二阶段：全部校验通过后再原子移动到目标位置
        for staged_path, target_path in plan:
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            os.replace(staged_path, target_path)
            size_kb = os.path.getsize(target_path) / 1024
            print(f"AVS 覆盖: {os.path.relpath(target_path, ANDROID_DIR)} ({size_kb:.0f} KB)")
        return True
    except Exception as e:
        print(f"AVS 库提取失败: {e}")
        return False
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def library_version_tokens(path, prefix):
    """从 .so 里取出某个库的符号版本节点号（如 LIBAVCODEC_63 → 63）。

    ELF 的版本节点名就存放在 .dynstr 的明文字符串里，这里按字节扫描即可，
    不需要 readelf（CI 与本地 Windows 都能跑）。
    """
    pattern = re.compile((prefix + r"_(\d+)").encode())
    with open(path, "rb") as f:
        data = f.read()
    return {int(m.group(1)) for m in pattern.finditer(data)}


# 引用方库 → 它依赖的 ffmpeg 库（版本节点必须由同 ABI 目录下那个 .so 提供）
VERSION_PROVIDERS = {
    "LIBAVCODEC": "libavcodec.so",
    "LIBAVFORMAT": "libavformat.so",
    "LIBAVUTIL": "libavutil.so",
    "LIBAVFILTER": "libavfilter.so",
    "LIBAVDEVICE": "libavdevice.so",
    "LIBSWSCALE": "libswscale.so",
    "LIBSWRESAMPLE": "libswresample.so",
}
# JNI 层（libplayer）与播放器核心（libmpv）会引用 ffmpeg 的符号版本，
# 混装新旧库时 dlopen 直接报 cannot locate symbol，播放器完全不可用
VERSION_CONSUMERS = ["libplayer.so", "libmpv.so"]


def verify_abi_lib_versions():
    """校验每个 ABI 目录里 libplayer/libmpv 引用的 ffmpeg 符号版本与随包的库一致。

    历史事故：32 位包里 libplayer.so 是按 LIBAVCODEC_62 编的，包内 libavcodec.so
    只导出 LIBAVCODEC_63，装到电视上 MPV 初始化直接 UnsatisfiedLinkError。
    这类混装必须在提取阶段就拦住，不能等到设备上才发现。
    """
    problems = []
    for arch in AVS_ARCHS:
        arch_dir = os.path.join(JNILIBS_DIR, arch)
        if not os.path.isdir(arch_dir):
            continue
        for consumer in VERSION_CONSUMERS:
            consumer_path = os.path.join(arch_dir, consumer)
            if not os.path.isfile(consumer_path):
                continue
            for prefix, provider_name in VERSION_PROVIDERS.items():
                needed = library_version_tokens(consumer_path, prefix)
                if not needed:
                    continue
                provider_path = os.path.join(arch_dir, provider_name)
                if not os.path.isfile(provider_path):
                    problems.append(f"[{arch}] {consumer} 需要 {prefix}_{sorted(needed)}，但缺少 {provider_name}")
                    continue
                provided = library_version_tokens(provider_path, prefix)
                missing = needed - provided
                if missing:
                    problems.append(
                        f"[{arch}] {consumer} 需要 {prefix}_{sorted(missing)}，"
                        f"但 {provider_name} 只提供 {prefix}_{sorted(provided)}")
    return problems


def main():
    print("=" * 60)
    print("提取 mpv-android native 库到 jniLibs（官方基座 + AVS 支持版覆盖）")
    print(f"jniLibs 目录: {JNILIBS_DIR}")
    print(f"AVS 来源: {AVS_BASE_URL}/{AVS_RELEASE_TAG}")
    print("=" * 60)

    success_count = 0
    for arch in ARCHS:
        print()
        apk_path = download_apk(arch)
        if extract_apk_so(apk_path, arch):
            success_count += 1

    print()
    print("-" * 60)
    print("覆盖 AVS 支持版解码库（CAVS/AVS2/AVS3/AV3A）")
    avs_ok = extract_avs_libs()

    version_problems = verify_abi_lib_versions() if avs_ok else []
    if version_problems:
        print()
        print("错误: 原生库 ffmpeg 符号版本不配套，装到设备上播放器会直接加载失败：")
        for p in version_problems:
            print(f"  - {p}")
        print("  32 位包出现该问题说明 AVS 包里的 libplayer.so 是旧 FFmpeg 编的，"
              "请先重跑 build-libmpv-android.yml 生成配套 assets")

    shaders_ok = False
    if os.path.isdir(SHADERS_DIR):
        shaders_ok = any(
            name.lower().endswith((".glsl", ".hook"))
            for name in os.listdir(SHADERS_DIR)
        )

    print()
    print("=" * 60)
    print(f"完成: 官方基座 {success_count}/{len(ARCHS)} 架构, "
          f"AVS 覆盖 {'成功' if avs_ok else '失败'}, "
          f"着色器 {'就绪' if shaders_ok else '缺失'}")

    # 列出最终结果
    if os.path.exists(JNILIBS_DIR):
        print("\njniLibs 目录内容:")
        for arch in ARCHS:
            arch_dir = os.path.join(JNILIBS_DIR, arch)
            if os.path.isdir(arch_dir):
                files = [f for f in os.listdir(arch_dir) if f.endswith('.so')]
                print(f"  {arch}/: {', '.join(sorted(files))}")
            else:
                print(f"  {arch}/: (缺失)")
    if os.path.exists(os.path.join(ASSETS_DIR, "model.bin")):
        print("\nassets/model.bin: 已就位")
    else:
        print("\nassets/model.bin: 缺失（AV3A 音频将无法解码）")
    if not shaders_ok:
        print(f"\n警告: {SHADERS_DIR} 中没有着色器文件，发布包所有 GLSL 预设将失效")
    print("=" * 60)

    return 0 if (success_count == len(ARCHS) and avs_ok and shaders_ok
                 and not version_problems) else 1


if __name__ == "__main__":
    sys.exit(main())
