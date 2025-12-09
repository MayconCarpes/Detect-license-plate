import numpy as np
import cv2
import easyocr
import torch

print("=== VERIFICAÇÃO DAS INSTALAÇÕES ===")
print(f"NumPy: {np.__version__}")
print(f"OpenCV: {cv2.__version__}")
print(f"EasyOCR: {easyocr.__version__}")
print(f"PyTorch: {torch.__version__}")
print(f"CUDA disponível: {torch.cuda.is_available()}")
if torch.cuda.is_available():
    print(f"GPU: {torch.cuda.get_device_name(0)}")