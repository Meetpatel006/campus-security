# VideoAnomalyDetector Configuration Updates

## Summary of Changes

This document outlines the configuration updates made to the VideoAnomalyDetector to properly align with the models being used.

## Key Changes Made

### 1. **Model Configuration Alignment**

#### Previous Configuration:
- Feature Extractor: `VideoMAEFeatureExtractor` from `MCG-NJU/videomae-base`
- Model: `OPear/videomae-large-finetuned-UCF-Crime`
- **Issue**: Mismatch between feature extractor and model

#### Updated Configuration:
- Image Processor: `AutoImageProcessor` from `OPear/videomae-large-finetuned-UCF-Crime`
- Model: `OPear/videomae-large-finetuned-UCF-Crime`
- **Benefit**: Perfect alignment between processor and model

### 2. **Crime Classes Update**

#### Previous Classes (14 classes):
```python
[
    'Abuse', 'Arrest', 'Arson', 'Assault', 'Burglary', 
    'Explosion', 'Fighting', 'Normal_Videos_for_Event_Recognition', 
    'RoadAccidents', 'Robbery', 'Shooting', 'Shoplifting', 
    'Stealing', 'Vandalism'
]
```

#### Updated Classes (14 classes):
```python
[
    'Abuse', 'Arrest', 'Arson', 'Assault', 'Burglary', 
    'Explosion', 'Fighting', 'Normal Videos', 
    'Road Accidents', 'Robbery', 'Shooting', 'Shoplifting', 
    'Stealing', 'Vandalism'
]
```

#### Key Changes:
- `'Normal_Videos_for_Event_Recognition'` → `'Normal Videos'`
- `'RoadAccidents'` → `'Road Accidents'` (space added)

### 3. **Enhanced Model Configuration**

#### Added Features:
- **Label Mapping**: Proper `label2id` and `id2label` mapping
- **Class Mapping**: Forward and reverse class mapping dictionaries
- **Model Parameters**: `ignore_mismatched_sizes=True` for robust loading

### 4. **Improved Input Processing**

#### Previous Method:
```python
inputs = self.feature_extractor(list(frames_255), return_tensors="pt").to(self.device)
```

#### Updated Method:
```python
inputs = self.image_processor(list(frames_255), return_tensors="pt")
inputs = {k: v.to(self.device) for k, v in inputs.items()}
```

#### Benefits:
- Better device handling
- More robust tensor processing
- Proper input preparation for the model

## Model Specifications

### OPear/videomae-large-finetuned-UCF-Crime
- **Base Model**: MCG-NJU/videomae-large
- **Dataset**: UCF-Crime Dataset
- **Accuracy**: 92.96% on validation set
- **Parameters**: ~323M
- **Input**: 16 frames at 224x224 resolution
- **Classes**: 14 crime types + normal videos

### Model Performance Metrics
- **Best Accuracy**: 92.96%
- **Evaluation Loss**: 0.15
- **Training Epochs**: 4
- **Learning Rate**: 5e-05
- **Batch Size**: 4

## Configuration Benefits

### 1. **Improved Accuracy**
- Proper model-processor alignment ensures optimal performance
- Correct class labels prevent misclassification

### 2. **Better Compatibility**
- Uses `AutoImageProcessor` for automatic configuration detection
- Handles model loading errors gracefully

### 3. **Enhanced Robustness**
- Proper label mapping prevents index errors
- Better error handling and logging

### 4. **Future-Proof Design**
- Easy to swap models with similar architecture
- Standardized input processing pipeline

## Testing

Run the test script to verify the configuration:

```bash
python test_updated_detector.py
```

The test covers:
- Model initialization
- Frame preprocessing
- Model loading
- Full prediction pipeline

## Usage Notes

### Input Requirements:
- **Frame Count**: Exactly 16 frames
- **Resolution**: Frames are automatically resized to 224x224
- **Format**: RGB color images

### Output Format:
```python
is_anomaly, predicted_class, metadata = detector.detect_anomaly(frames)
```

Where:
- `is_anomaly`: Boolean indicating if anomaly detected
- `predicted_class`: String from the 14 crime classes
- `metadata`: Dictionary with confidence scores and additional info

### Threshold Configuration:
- **Confidence Threshold**: 0.65 (65%)
- **Minimum Anomaly Confidence**: 0.50 (50%)
- **Anomaly Threshold**: 0.40 (40%)

## Dependencies

Ensure you have the required packages:
```bash
pip install torch torchvision transformers opencv-python numpy
```

## Troubleshooting

### Common Issues:

1. **Model Loading Error**
   - Ensure stable internet connection for model download
   - Check CUDA availability if using GPU

2. **Input Shape Error**
   - Verify exactly 16 frames are provided
   - Check frame dimensions are valid

3. **Memory Issues**
   - Reduce batch size or use CPU if GPU memory is insufficient
   - Ensure sufficient system RAM for model loading

This configuration update ensures optimal performance and compatibility with the latest VideoMAE models for crime detection tasks.
