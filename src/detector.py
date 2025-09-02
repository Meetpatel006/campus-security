import torch
import torch.nn as nn
import torch.nn.functional as F
import numpy as np
import cv2
from collections import deque
from transformers import AutoImageProcessor, VideoMAEForVideoClassification
from huggingface_hub import login
import logging
import os

logger = logging.getLogger(__name__)

class VideoAnomalyDetector:
    """
    Multi-model ensemble for robust anomaly detection
    Uses OPear's VideoMAE model fine-tuned on UCF-Crime dataset
    """
    def __init__(self, device='cuda' if torch.cuda.is_available() else 'cpu', hf_token=None):
        self.device = device
        self.frame_buffer = deque(maxlen=4)  # Reduced to 4 frames for real-time response
        
        # Set up Hugging Face authentication
        self.hf_token = hf_token or os.getenv('HF_TOKEN') or os.getenv('HUGGING_FACE_TOKEN')
        if self.hf_token:
            try:
                login(token=self.hf_token)
                logger.info("Successfully authenticated with Hugging Face")
            except Exception as e:
                logger.warning(f"Failed to authenticate with Hugging Face: {e}")
        else:
            logger.warning("No Hugging Face token provided. Some models may not be accessible.")
        
        # Updated crime classes based on OPear/videomae-large-finetuned-UCF-Crime model
        # These are the exact 14 classes from the UCF-Crime dataset
        self.crime_classes = [
            'Abuse', 'Arrest', 'Arson', 'Assault', 'Burglary', 
            'Explosion', 'Fighting', 'Normal Videos', 
            'Road Accidents', 'Robbery', 'Shooting', 'Shoplifting', 
            'Stealing', 'Vandalism'
        ]
        # Create class mapping for proper label handling
        self.class_mapping = {class_name: idx for idx, class_name in enumerate(self.crime_classes)}
        self.reverse_mapping = {idx: class_name for class_name, idx in self.class_mapping.items()}
        
        self.load_models()
        self.anomaly_threshold = 0.4  # Balanced threshold
        self.confidence_threshold = 0.65  # Lowered to 65% from 75%
        self.minimum_anomaly_confidence = 0.5  # Lowered to 50% from 60%

    def load_models(self):
        try:
            logger.info("Loading VideoMAE model...")
            
            # Try to load the gated OPear model first
            try:
                # Use AutoImageProcessor with fast tokenization for better performance
                self.image_processor = AutoImageProcessor.from_pretrained(
                    "OPear/videomae-large-finetuned-UCF-Crime",
                    token=self.hf_token,
                    use_fast=True  # Enable fast image processing
                )
                
                # Load the fine-tuned VideoMAE model with proper label mapping
                self.videomae_model = VideoMAEForVideoClassification.from_pretrained(
                    "OPear/videomae-large-finetuned-UCF-Crime",
                    label2id=self.class_mapping,
                    id2label=self.reverse_mapping,
                    ignore_mismatched_sizes=True,
                    token=self.hf_token,
                    torch_dtype=torch.float16 if self.device != 'cpu' else torch.float32,  # Use half precision on GPU
                ).to(self.device)
                logger.info("Successfully loaded OPear/videomae-large-finetuned-UCF-Crime model")
                
            except Exception as e:
                logger.warning(f"Failed to load OPear model: {e}")
                logger.info("Falling back to archit11/videomae-base-finetuned-ucfcrime-full model...")
                
                # Fallback to the public archit11 model
                self.image_processor = AutoImageProcessor.from_pretrained(
                    "archit11/videomae-base-finetuned-ucfcrime-full",
                    use_fast=True  # Enable fast image processing
                )
                
                self.videomae_model = VideoMAEForVideoClassification.from_pretrained(
                    "archit11/videomae-base-finetuned-ucfcrime-full",
                    label2id=self.class_mapping,
                    id2label=self.reverse_mapping,
                    ignore_mismatched_sizes=True,
                    torch_dtype=torch.float16 if self.device != 'cpu' else torch.float32,  # Use half precision on GPU
                ).to(self.device)
                logger.info("Successfully loaded fallback model: archit11/videomae-base-finetuned-ucfcrime-full")
            
            self.videomae_model.eval()
            
            # Build simplified I3D model for ensemble (keeping for robustness)
            self.i3d_model = self.build_i3d_model()
            logger.info("Models loaded successfully")
            
        except Exception as e:
            logger.error(f"Error loading models: {e}")
            raise

    def build_i3d_model(self):
        num_classes = len(self.crime_classes)
        
        class I3DFeatureExtractor(nn.Module):
            def __init__(self, num_classes):
                super().__init__()
                self.conv3d1 = nn.Conv3d(3, 64, kernel_size=(3, 3, 3), padding=1)
                self.conv3d2 = nn.Conv3d(64, 128, kernel_size=(3, 3, 3), padding=1)
                self.conv3d3 = nn.Conv3d(128, 256, kernel_size=(3, 3, 3), padding=1)
                self.pool = nn.AdaptiveAvgPool3d((1, 1, 1))
                self.classifier = nn.Linear(256, num_classes)
                self.dropout = nn.Dropout(0.3)
                
            def forward(self, x):
                x = F.relu(self.conv3d1(x))
                x = F.max_pool3d(x, kernel_size=2)
                x = F.relu(self.conv3d2(x))
                x = F.max_pool3d(x, kernel_size=2)
                x = F.relu(self.conv3d3(x))
                x = self.pool(x)
                x = x.view(x.size(0), -1)
                x = self.dropout(x)
                return self.classifier(x)
                
        model = I3DFeatureExtractor(num_classes)
        model.to(self.device)
        model.eval()
        return model

    def preprocess_frames(self, frames):
        processed_frames = []
        for frame in frames:
            # Convert BGR to RGB if needed (OpenCV uses BGR, but models expect RGB)
            if len(frame.shape) == 3 and frame.shape[2] == 3:
                # Convert to RGB for consistent processing
                frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            else:
                frame_rgb = frame
            
            # Resize frame to the exact size expected by VideoMAE (224x224)
            resized = cv2.resize(frame_rgb, (224, 224), interpolation=cv2.INTER_LINEAR)
            
            # Normalize pixel values to [0, 1] range
            normalized = resized.astype(np.float32) / 255.0
            
            processed_frames.append(normalized)
        
        return np.array(processed_frames)

    def detect_anomaly(self, frames):
        # Support 1-4 frames for real-time processing, expand internally for VideoMAE
        if len(frames) < 1 or len(frames) > 16:
            logger.warning(f"Expected 1-16 frames, got {len(frames)}. Returning normal classification.")
            return False, "Normal Videos", {
                'final_confidence': 0.0,
                'error': 'Invalid frame count'
            }
            
        try:
            processed_frames = self.preprocess_frames(frames)
            
            # Check if frames have sufficient variation (detect truly static/blank frames)
            # Calculate temporal variance between consecutive frames (if we have multiple frames)
            temporal_variances = []
            if len(processed_frames) > 1:
                for i in range(1, len(processed_frames)):
                    diff = np.abs(processed_frames[i] - processed_frames[i-1])
                    temporal_variances.append(np.var(diff))
                
                avg_temporal_variance = np.mean(temporal_variances)
                logger.info(f"Temporal variance: {avg_temporal_variance:.6f}")
                
                # Only filter out truly static content (very low threshold for live camera feeds)
                if avg_temporal_variance < 0.0001:  # Even lower threshold for live feeds
                    logger.info(f"Very low temporal variance detected ({avg_temporal_variance:.6f}), likely static content. Returning normal classification.")
                    return False, "Normal Videos", {
                        'final_confidence': 0.0,
                        'temporal_variance': float(avg_temporal_variance),
                        'note': 'Static content detected'
                    }
            else:
                # Single frame - calculate variance within the frame itself
                avg_temporal_variance = np.var(processed_frames[0])
                logger.info(f"Single frame variance: {avg_temporal_variance:.6f}")
            
            videomae_result = self.predict_videomae(processed_frames)
            i3d_result = self.predict_i3d(processed_frames)
            final_prediction = self.ensemble_decision(videomae_result, i3d_result)
            
            return final_prediction
            
        except Exception as e:
            logger.error(f"Error in anomaly detection: {e}")
            return False, "Normal Videos", {
                'final_confidence': 0.0,
                'error': str(e)
            }

    def predict_videomae(self, frames):
        # Convert normalized frames back to 0-255 range for VideoMAE
        frames_255 = (frames * 255).astype(np.uint8)
        
        # Ensure we have exactly 16 frames for VideoMAE by expanding smaller sequences
        if len(frames_255) == 1:
            # Repeat single frame 16 times for static analysis
            frames_255 = np.repeat(frames_255, 16, axis=0)
        elif len(frames_255) == 2:
            # Repeat each frame 8 times
            frames_255 = np.repeat(frames_255, 8, axis=0)
        elif len(frames_255) == 4:
            # Repeat each frame 4 times
            frames_255 = np.repeat(frames_255, 4, axis=0)
        elif len(frames_255) == 8:
            # Duplicate frames to get 16 frames
            frames_255 = np.repeat(frames_255, 2, axis=0)
        elif len(frames_255) != 16:
            # Sample or pad to get exactly 16 frames
            if len(frames_255) > 16:
                indices = np.linspace(0, len(frames_255) - 1, 16, dtype=int)
                frames_255 = frames_255[indices]
            else:
                # Pad by repeating frames cyclically
                while len(frames_255) < 16:
                    frames_255 = np.append(frames_255, frames_255[:min(16-len(frames_255), len(frames_255))], axis=0)
        
        with torch.no_grad():
            # Convert to list for the image processor
            frame_list = [frame for frame in frames_255]
            
            # Use the image processor with proper video input
            inputs = self.image_processor(frame_list, return_tensors="pt")
            
            # Move inputs to device
            if self.device != 'cpu':
                inputs = {k: v.to(self.device) for k, v in inputs.items()}
            else:
                inputs = {k: v.to(self.device) for k, v in inputs.items()}
            
            # Use autocast for mixed precision inference if on GPU
            if self.device != 'cpu':
                with torch.amp.autocast('cuda'):
                    outputs = self.videomae_model(**inputs)
            else:
                outputs = self.videomae_model(**inputs)
            
            logits = outputs.logits
            probabilities = F.softmax(logits, dim=-1)
            confidence, predicted_class_idx = torch.max(probabilities, 1)
            predicted_class = self.crime_classes[predicted_class_idx.item()]
            
            return {
                'class': predicted_class,
                'confidence': confidence.item(),
                'probabilities': probabilities.cpu().numpy()[0]
            }

    def predict_i3d(self, frames):
        # Frames are already normalized to [0, 1], which is good for I3D
        frames_tensor = torch.FloatTensor(frames).permute(0, 3, 1, 2)
        frames_tensor = frames_tensor.unsqueeze(0).permute(0, 2, 1, 3, 4)
        frames_tensor = frames_tensor.to(self.device)
        
        with torch.no_grad():
            outputs = self.i3d_model(frames_tensor)
            probabilities = F.softmax(outputs, dim=-1)
            confidence, predicted_class_idx = torch.max(probabilities, 1)
            predicted_class = self.crime_classes[predicted_class_idx.item()]
            
            return {
                'class': predicted_class,
                'confidence': confidence.item(),
                'probabilities': probabilities.cpu().numpy()[0]
            }

    def ensemble_decision(self, videomae_result, i3d_result):
        videomae_weight = 0.8  # Increased VideoMAE weight as it's more reliable
        i3d_weight = 0.2       # Decreased I3D weight as custom model may be less reliable
        
        combined_probs = (
            videomae_weight * videomae_result['probabilities'] +
            i3d_weight * i3d_result['probabilities']
        )
        
        final_confidence = np.max(combined_probs)
        final_class_idx = np.argmax(combined_probs)
        final_class = self.crime_classes[final_class_idx]
        
        # Enhanced anomaly detection logic with multiple checks
        # Updated to use correct class name from OPear model
        is_normal = final_class == 'Normal Videos'
        meets_confidence_threshold = final_confidence > self.confidence_threshold
        meets_minimum_anomaly_confidence = final_confidence > self.minimum_anomaly_confidence
        
        # Check if both models agree on non-normal content (more lenient approach)
        videomae_non_normal = videomae_result['class'] != 'Normal Videos'
        i3d_non_normal = i3d_result['class'] != 'Normal Videos'
        models_agree_on_anomaly = videomae_non_normal and i3d_non_normal
        
        # At least one model should have reasonable confidence
        any_model_confident = (videomae_result['confidence'] > 0.3) or (i3d_result['confidence'] > 0.3)
        
        is_anomaly = bool(
            not is_normal and 
            meets_minimum_anomaly_confidence and  # Must meet minimum threshold
            any_model_confident and  # At least one model should be somewhat confident
            (meets_confidence_threshold or models_agree_on_anomaly)  # Either high confidence OR both models agree
        )
        
        # Additional logging for debugging
        logger.info(f"Detection analysis: Class={final_class}, Confidence={final_confidence:.3f}, "
                   f"VideoMAE_conf={videomae_result['confidence']:.3f}, I3D_conf={i3d_result['confidence']:.3f}, "
                   f"Is_anomaly={is_anomaly}, Models_agree={models_agree_on_anomaly}")
        
        return is_anomaly, final_class, {
            'final_confidence': float(final_confidence),
            'videomae_confidence': videomae_result['confidence'],
            'i3d_confidence': i3d_result['confidence'],
            'class_probabilities': combined_probs.tolist(),
            'confidence_threshold': self.confidence_threshold,
            'minimum_anomaly_confidence': self.minimum_anomaly_confidence,
            'meets_thresholds': {
                'confidence': bool(meets_confidence_threshold),
                'minimum_anomaly': bool(meets_minimum_anomaly_confidence),
                'any_model_confident': bool(any_model_confident),
                'models_agree_on_anomaly': bool(models_agree_on_anomaly)
            }
        }
