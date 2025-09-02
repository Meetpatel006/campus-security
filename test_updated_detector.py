#!/usr/bin/env python3
"""
Test script for the updated VideoAnomalyDetector with correct model configurations
"""

import sys
import os
import numpy as np
import cv2
import logging

# Add src directory to path
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

from detector import VideoAnomalyDetector

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_detector_initialization():
    """Test if the detector initializes correctly with new configuration"""
    try:
        logger.info("Testing detector initialization...")
        detector = VideoAnomalyDetector()
        
        # Check if crime classes are correctly configured
        expected_classes = [
            'Abuse', 'Arrest', 'Arson', 'Assault', 'Burglary', 
            'Explosion', 'Fighting', 'Normal Videos', 
            'Road Accidents', 'Robbery', 'Shooting', 'Shoplifting', 
            'Stealing', 'Vandalism'
        ]
        
        assert detector.crime_classes == expected_classes, f"Crime classes mismatch. Expected: {expected_classes}, Got: {detector.crime_classes}"
        assert len(detector.crime_classes) == 14, f"Expected 14 classes, got {len(detector.crime_classes)}"
        
        # Check class mappings
        assert len(detector.class_mapping) == 14, f"Class mapping should have 14 entries, got {len(detector.class_mapping)}"
        assert len(detector.reverse_mapping) == 14, f"Reverse mapping should have 14 entries, got {len(detector.reverse_mapping)}"
        
        # Verify that Normal Videos is at index 7 (as per UCF-Crime dataset)
        assert detector.class_mapping['Normal Videos'] == 7, f"Normal Videos should be at index 7, got {detector.class_mapping['Normal Videos']}"
        
        logger.info("✅ Detector initialization test passed!")
        return True
        
    except Exception as e:
        logger.error(f"❌ Detector initialization test failed: {e}")
        return False

def create_dummy_frames(num_frames=16, height=224, width=224):
    """Create dummy frames for testing"""
    frames = []
    for i in range(num_frames):
        # Create a frame with some variation
        frame = np.random.randint(0, 255, (height, width, 3), dtype=np.uint8)
        # Add some pattern to make it look more realistic
        cv2.rectangle(frame, (50, 50), (150, 150), (255, 255, 255), -1)
        frames.append(frame)
    return frames

def test_preprocessing():
    """Test frame preprocessing"""
    try:
        logger.info("Testing frame preprocessing...")
        detector = VideoAnomalyDetector()
        
        # Create dummy frames
        frames = create_dummy_frames()
        
        # Test preprocessing
        processed_frames = detector.preprocess_frames(frames)
        
        # Check output shape and type
        assert processed_frames.shape == (16, 224, 224, 3), f"Expected shape (16, 224, 224, 3), got {processed_frames.shape}"
        assert processed_frames.dtype == np.float32, f"Expected float32, got {processed_frames.dtype}"
        assert 0 <= processed_frames.min() and processed_frames.max() <= 1, f"Values should be in [0, 1] range"
        
        logger.info("✅ Frame preprocessing test passed!")
        return True
        
    except Exception as e:
        logger.error(f"❌ Frame preprocessing test failed: {e}")
        return False

def test_model_loading():
    """Test if models load correctly"""
    try:
        logger.info("Testing model loading...")
        detector = VideoAnomalyDetector()
        
        # Check if models are loaded
        assert hasattr(detector, 'image_processor'), "image_processor not found"
        assert hasattr(detector, 'videomae_model'), "videomae_model not found"
        assert hasattr(detector, 'i3d_model'), "i3d_model not found"
        
        # Check if models are on correct device
        assert str(detector.videomae_model.device).startswith(detector.device), f"VideoMAE model not on correct device"
        
        logger.info("✅ Model loading test passed!")
        return True
        
    except Exception as e:
        logger.error(f"❌ Model loading test failed: {e}")
        return False

def test_prediction_pipeline():
    """Test the full prediction pipeline"""
    try:
        logger.info("Testing prediction pipeline...")
        detector = VideoAnomalyDetector()
        
        # Create dummy frames
        frames = create_dummy_frames()
        
        # Test detection
        is_anomaly, predicted_class, metadata = detector.detect_anomaly(frames)
        
        # Check outputs
        assert isinstance(is_anomaly, bool), f"is_anomaly should be bool, got {type(is_anomaly)}"
        assert predicted_class in detector.crime_classes, f"Predicted class '{predicted_class}' not in crime classes"
        assert isinstance(metadata, dict), f"metadata should be dict, got {type(metadata)}"
        assert 'final_confidence' in metadata, "final_confidence not in metadata"
        
        logger.info(f"✅ Prediction pipeline test passed! Predicted: {predicted_class}, Anomaly: {is_anomaly}")
        return True
        
    except Exception as e:
        logger.error(f"❌ Prediction pipeline test failed: {e}")
        return False

def main():
    """Run all tests"""
    logger.info("🚀 Starting VideoAnomalyDetector tests with updated configuration...")
    
    tests = [
        test_detector_initialization,
        test_preprocessing,
        test_model_loading,
        test_prediction_pipeline
    ]
    
    passed = 0
    total = len(tests)
    
    for test in tests:
        if test():
            passed += 1
        print("-" * 50)
    
    logger.info(f"📊 Test Results: {passed}/{total} tests passed")
    
    if passed == total:
        logger.info("🎉 All tests passed! The detector is working correctly with the updated configuration.")
    else:
        logger.warning("⚠️ Some tests failed. Please check the implementation.")
    
    return passed == total

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
