import os
import tkinter as tk
from tkinter import filedialog
import cv2
import numpy as np
from PIL import Image

def read_image(path):
    with Image.open(path) as img:
        if img.mode == "I" or img.mode.startswith("I;16"):
            arr = np.asarray(img)
            peak = 65535.0 if arr.dtype == np.uint16 else (float(arr.max()) if arr.size else 0.0)
            scale = 255.0 / peak if peak > 0 else 1.0
            arr = np.clip(arr.astype(np.float32) * scale, 0, 255).astype(np.uint8)
            return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)

        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)

        img_rgb = img.convert("RGB")
        return cv2.cvtColor(np.array(img_rgb), cv2.COLOR_RGB2BGR)

def save_image(path, img):
    img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(img_rgb)

    base, _ = os.path.splitext(path)
    out_path = base + ".tif"

    pil_img.save(out_path, format="TIFF", dpi=(600, 600), compression="tiff_lzw")

BACKGROUND_PERCENTILE = 90.0


def _validate_bgr_image(img):
    if not isinstance(img, np.ndarray) or img.size == 0 or img.ndim != 3 or img.shape[2] != 3:
        raise ValueError("需要非空的三通道 BGR 图像")


def estimate_background_lab(img, percentile=BACKGROUND_PERCENTILE):
    _validate_bgr_image(img)
    if not 0.0 <= percentile <= 100.0:
        raise ValueError("背景百分位必须介于 0 与 100 之间")

    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    lightness = lab[:, :, 0]
    threshold = np.percentile(lightness, percentile)
    background_pixels = lab[lightness >= threshold]

    if background_pixels.size == 0 or not np.isfinite(background_pixels).all():
        raise ValueError("无法估计有限的图像背景基线")

    return np.median(background_pixels, axis=0).astype(np.float32)


def background_anchored_normalize(target_img, ref_img, percentile=BACKGROUND_PERCENTILE):
    target_background = estimate_background_lab(target_img, percentile)
    reference_background = estimate_background_lab(ref_img, percentile)
    offsets = reference_background - target_background

    if np.allclose(offsets, 0.0, atol=1e-6):
        return target_img.copy(), offsets

    target_lab = cv2.cvtColor(target_img, cv2.COLOR_BGR2LAB).astype(np.float32)
    normalized_lab = target_lab + offsets.reshape(1, 1, 3)
    normalized_lab = np.clip(normalized_lab, 0, 255).astype(np.uint8)
    normalized_bgr = cv2.cvtColor(normalized_lab, cv2.COLOR_LAB2BGR)
    return normalized_bgr, offsets

def main():
    try:
        root = tk.Tk()
        root.withdraw()

        print("=" * 62)
        print("细胞图像背景锚定归一化程序（600 dpi TIFF 输出）")
        print("Background-Anchored Normalization：仅校正采集条件导致的背景偏移")
        print("=" * 62)

        print("步骤 1/3：选择参考图像（同批次采集、背景亮度与白平衡具代表性）")
        ref_path = filedialog.askopenfilename(title="选择参考图像")
        if not ref_path: return
        
        print("步骤 2/3：选择待归一化图像所在目录")
        input_dir = filedialog.askdirectory(title="选择待归一化图像目录")
        if not input_dir: return

        print("步骤 3/3：选择结果输出目录")
        output_dir = filedialog.askdirectory(title="选择结果输出目录")
        if not output_dir: return

        print("\n正在估计参考图像背景基线……")
        reference = read_image(ref_path)
        print("  颜色空间：CIELAB（OpenCV 8 位编码）")
        print("  背景估计：亮度通道第 90 百分位以上像素的逐通道中位数")
        print("  归一化模型：逐通道常量偏移；不缩放对比度，不做全图统计匹配")

        valid_exts = ('.png', '.jpg', '.jpeg', '.tif', '.tiff')
        files = sorted(f for f in os.listdir(input_dir) if f.lower().endswith(valid_exts))
        
        print(f"\n待归一化图像 {len(files)} 幅；输出为 TIFF（LZW 无损压缩），标称分辨率 600 dpi。")
        print("注：600 dpi 仅写入文件元数据，不改变像素尺寸；偏移量 ΔL/Δa/Δb 以 OpenCV 8 位 CIELAB 编码计。")

        for i, filename in enumerate(files):
            img_path = os.path.join(input_dir, filename)
            out_path = os.path.join(output_dir, filename)
            
            try:
                image = read_image(img_path)
                normalized_img, offsets = background_anchored_normalize(image, reference)
                save_image(out_path, normalized_img)
                print(
                    f"[{i+1}/{len(files)}] 完成 {os.path.splitext(filename)[0]}.tif  "
                    f"ΔL={offsets[0]:+.1f}  Δa={offsets[1]:+.1f}  Δb={offsets[2]:+.1f}"
                )
                
            except Exception as e:
                print(f"[{i+1}/{len(files)}] 跳过 {filename}：{e}")

        print("\n归一化完成，结果已按 600 dpi、LZW 无损 TIFF 写出。")
        print("本步骤仅消除采集条件引起的背景基线偏移，不改变前景相对背景的对比关系；")
        print("组间染色与细胞密度差异应依据统一的分割与计数参数判读，原始图像须完整保留以备核查。")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n程序异常终止：{e}")
    finally:
        input("\n按 Enter 键退出。")

if __name__ == "__main__":
    main()