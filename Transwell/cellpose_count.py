import os
import warnings
warnings.filterwarnings('ignore')
os.environ["PYTHONWARNINGS"] = "ignore"

import cv2
import numpy as np
import pandas as pd
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from skimage import measure, color

try:
    from cellpose import models, utils
except ImportError:
    print("错误: 未找到 cellpose 库！")
    print("请在 VS Code 底部的终端中运行以下命令安装：")
    print("pip install cellpose opencv-python pandas scikit-image numpy")
    print("如需使用 cpdino 模型还需: pip install git+https://github.com/facebookresearch/dinov3")
    exit()

def main():
    root = tk.Tk()
    root.withdraw()  
    messagebox.showinfo("提示", "请选择你要处理的图片文件夹")
    input_dir = filedialog.askdirectory(title="选择图片文件夹")
    
    if not input_dir:
        print("未选择文件夹，程序已退出。")
        return

    csv_path = os.path.join(input_dir, "AI_Result.csv")
    detail_csv_path = os.path.join(input_dir, "AI_Detail_Result.csv")

    print("正在加载预训练模型 (初次加载可能需要下载模型权重)...")
    # 开启 GPU 加速，使用 Cellpose-SAM 模型
    # 升级到最新版: pip install cellpose --upgrade
    # 可选模型: 'cpsam_v2'(推荐), 'cpdino'(需安装dinov3), 'cpdino-vitb'(轻量), 'cpsam'(旧版)
    model = models.CellposeModel(gpu=True, pretrained_model='cpsam_v2')
    #pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
    results = []
    detail_results = []  
    valid_extensions = ('.tif', '.png', '.jpg', '.jpeg')
    file_list = [f for f in os.listdir(input_dir) if f.lower().endswith(valid_extensions)]

    if not file_list:
        print("指定文件夹内未找到支持的图片格式。")
        return

    print("正在预扫描图片尺寸分布...")
    diam_counts = {}
    for f in file_list:
        img_test = cv2.imread(os.path.join(input_dir, f), cv2.IMREAD_UNCHANGED)
        if img_test is not None:
            h, w = img_test.shape[:2]
            diag = (w**2 + h**2)**0.5
            d = int(max(20, round(0.04525 * diag - 51.44)))
            diam_counts[d] = diam_counts.get(d, 0) + 1

    user_diam_overrides = {}
    if diam_counts:
        diag_win = tk.Toplevel(root)
        diag_win.title("设置细胞直径")
        tk.Label(diag_win, text="已计算出以下组别的细胞直径，请确认或直接修改：").grid(row=0, column=0, columnspan=2, padx=10, pady=10)
        
        entries = {}
        for idx, (d, c) in enumerate(diam_counts.items(), start=1):
            tk.Label(diag_win, text=f"自动计算值: {d}px ({c}张图片) -> 修改为:").grid(row=idx, column=0, sticky='e', padx=5, pady=5)
            ent = tk.Entry(diag_win, width=10)
            ent.insert(0, str(d))
            ent.grid(row=idx, column=1, sticky='w', padx=5, pady=5)
            entries[d] = ent
            
        def on_ok():
            for d, ent in entries.items():
                try:
                    user_diam_overrides[d] = int(ent.get())
                except ValueError:
                    user_diam_overrides[d] = d
            diag_win.destroy()
            
        tk.Button(diag_win, text="确定", command=on_ok, width=15).grid(row=len(diam_counts)+1, column=0, columnspan=2, pady=10)
        
        diag_win.update_idletasks()
        w = diag_win.winfo_width()
        h = diag_win.winfo_height()
        ws = diag_win.winfo_screenwidth()
        hs = diag_win.winfo_screenheight()
        x = (ws//2) - (w//2)
        y = (hs//2) - (h//2)
        diag_win.geometry('+%d+%d' % (x, y))
        
        diag_win.attributes("-topmost", True)
        diag_win.focus_force()
        diag_win.grab_set()
        root.wait_window(diag_win)

    print(f"找到 {len(file_list)} 张图片，开始批量分割...")

    for i, file_name in enumerate(file_list, 1):
        print(f"[{i}/{len(file_list)}] 正在处理: {file_name}")
        img_path = os.path.join(input_dir, file_name)
        
        # 使用 OpenCV 读取图片
        img = cv2.imread(img_path)
        if img is None:
            continue
        
        img_height, img_width = img.shape[:2]
        
        # 根据动态映射表确定最终使用的直径
        diag_len = (img_width**2 + img_height**2)**0.5
        orig_diam = int(max(20, round(0.04525 * diag_len - 51.44)))
        
        ai_diam = user_diam_overrides.get(orig_diam, orig_diam)
        log_diam_name = str(ai_diam)
        auto_min_size = int(3.14159 * ((ai_diam / 2) ** 2) * 0.2)
        print(f"     => 图片大小 {img_width}x{img_height}，采用直径：{ai_diam}px")
        
        # 准备图片专属的文件夹三级排布
        base_name, ext = os.path.splitext(file_name)
        diam_folder = os.path.join(input_dir, f"{log_diam_name}pixel")
        img_folder = os.path.join(diam_folder, base_name)
        os.makedirs(img_folder, exist_ok=True)

        green_channel = img[:, :, 1]
        img_inv = cv2.bitwise_not(green_channel)

        
        masks, flows, styles = model.eval(
            img_inv, 
            diameter=ai_diam,
            flow_threshold=0.8,       # [修改点] 提高 flow_threshold 放宽形状约束，完美适配偏圆形、方形规则细胞
            cellprob_threshold=-0.1,  # [修改点] 微调概率阈值，防止规则边缘像素被意外丢弃
            min_size=auto_min_size    
        )

        props = measure.regionprops(masks)
        count = len(props)
        total_area = sum(p.area for p in props)
        image_area = img_width * img_height
        
        avg_size = total_area / count if count > 0 else 0
        percent_area = (total_area / image_area) * 100

        outline_img = img.copy()
        
        # 固定随机数种子，确保多次处理同一组图片时伪彩颜色分配一致
        np.random.seed(42) 
        
        for prop in props:
            c_id = prop.label    # 获取独立细胞的 ID
            c_area = prop.area   # 获取独立面积
            
            # 为每个小细胞随机生成一种高对比度亮色 BGR
            bgr_color = (int(np.random.randint(50, 255)), int(np.random.randint(50, 255)), int(np.random.randint(150, 255)))
            
            cell_mask = (masks == c_id).astype(np.uint8)
            
            # [修改点] 对于偏圆形、方形，距离变换可能会因为平台效应导致中心稍偏
            # 使用连通域几何矩，能在这个规则图形内部计算出最为完美的绝对视觉中心
            M = cv2.moments(cell_mask)
            if M["m00"] != 0:
                cx = int(M["m10"] / M["m00"])
                cy = int(M["m01"] / M["m00"])
            else:
                dist_transform = cv2.distanceTransform(cell_mask, cv2.DIST_L2, 5)
                _, max_val, _, max_loc = cv2.minMaxLoc(dist_transform)
                cx, cy = max_loc  # 这个 cx, cy 必定在细胞肚子里最核心的位置！
            
            # 获取文本尺寸，让整个字符串精准居中在这个核心点上
            text_str = str(c_id)
            font_scale = 0.3
            thickness = 1
            font = cv2.FONT_HERSHEY_SIMPLEX
            (text_width, text_height), _ = cv2.getTextSize(text_str, font, font_scale, thickness)
            
            # 修正起始坐标，使数字完全以 (cx, cy) 为中心居中绘制
            text_x = int(cx - text_width / 2)
            text_y = int(cy + text_height / 2)

            
            contours, _ = cv2.findContours(cell_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            
            # [修改点] 使用多边形逼近算法去除预测边缘的像素锯齿
            # 从而完美平滑并还原偏原形的外在弧度和方形笔直的轮廓线
            if contours:
                epsilon = 0.005 * cv2.arcLength(contours[0], True)
                approx = cv2.approxPolyDP(contours[0], epsilon, True)
                # 在原图上画出该细胞独立配色的描边边界
                cv2.drawContours(outline_img, [approx], -1, bgr_color, 2)
            
            # 将数字绘制在最深内切圆的中心点上
            cv2.putText(outline_img, text_str, (text_x, text_y), 
                        font, font_scale, (0, 0, 0), thickness, cv2.LINE_AA)
            
            # 追加到详细结果列表中
            detail_results.append({
                "File Name": file_name,
                "Auto Diam (px)": ai_diam,
                "Cell ID": c_id,
                "Area": c_area,
                "Centroid_X": round(cx, 1),
                "Centroid_Y": round(cy, 1)
            })

        cv2.imwrite(os.path.join(img_folder, f"{base_name}_Outlines{ext}"), outline_img)

        
        label_rgb = color.label2rgb(masks, bg_label=0, bg_color=(0, 0, 0))
        # skimage 输出的是 0.0~1.0 的 RGB 浮点数，转换为 0-255 的 BGR 格式保存
        label_bgr = (label_rgb[:, :, ::-1] * 255).astype(np.uint8)
        
        cv2.imwrite(os.path.join(img_folder, f"{base_name}_LabelMaps{ext}"), label_bgr)

        
        # 使用 numpy.hstack 将轮廓图和伪彩图水平拼接 (左: outline, 右: label)
        combined_img = np.hstack((outline_img, label_bgr))
        cv2.imwrite(os.path.join(img_folder, f"{base_name}_Combined{ext}"), combined_img)

        
        results.append({
            "File Name": file_name,
            "Auto Diam (px)": ai_diam,
            "Count": count,
            "Total Area": total_area,
            "Average Size": round(avg_size, 3),
            "% Area": round(percent_area, 3),
            "Image Area": image_area
        })

    
    if results:
        # 保存：所有照片的均值折算表
        df = pd.DataFrame(results)
        df.to_csv(csv_path, index=False, encoding='utf-8-sig')
        
        
        detail_csv_path = os.path.join(input_dir, "AI_Detail_Result.csv")
        df_details = pd.DataFrame(detail_results)
        df_details.to_csv(detail_csv_path, index=False, encoding='utf-8-sig')
        
        print(f"\n处理完毕！结果保存至：\n概要: {csv_path}\n详情: {detail_csv_path}")
        messagebox.showinfo("完成", f"共处理了 {len(results)} 张图片。")

if __name__ == '__main__':
    main()
