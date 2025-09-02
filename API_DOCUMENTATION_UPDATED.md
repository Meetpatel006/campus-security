# Campus Safety API Documentation - Updated

## Overview
The Campus Safety API provides endpoints for real-time video monitoring, anomaly detection, and alert management. The API now supports video upload to Azure Blob Storage and processing for anomaly detection.

## Base URL
```
https://your-app-name.modal.run
```

## Environment Variables

The following environment variables need to be configured:

```bash
# Azure Storage Configuration
AZURE_STORAGE_ACCOUNT_NAME=your-storage-account
AZURE_STORAGE_KEY=your-storage-key
AZURE_BLOB_ENDPOINT=https://your-account.blob.core.windows.net/
AZURE_CONTAINER_NAME=campus-safety-videos

# Camera Configuration (optional)
CAMERA_SOURCES=0,1,2  # Comma-separated camera sources
```

## New Video Processing Endpoints

### 1. Upload Video to Azure Blob Storage
```http
POST /api/upload/video
```

**Headers:**
- `Content-Type: application/json`

**Request Body:**
```json
{
  "video_data": "data:video/mp4;base64,{base64_encoded_video}",
  "camera_id": 1,
  "location": "Main Campus Entrance"
}
```

**Response:**
```json
{
  "video_id": "uuid-string",
  "video_url": "https://storage.blob.core.windows.net/...",
  "blob_name": "uuid.mp4",
  "message": "Video uploaded successfully to Azure Blob Storage"
}
```

### 2. Process Video from URL
```http
POST /api/detect/video
```

**Headers:**

- `Content-Type: application/json`

**Request Body:**
```json
{
  "video_url": "https://storage.blob.core.windows.net/...",
  "camera_id": 1,
  "location": "Main Campus Entrance"
}
```

**Response:**
```json
{
  "video_id": "uuid-string",
  "camera_id": 1,
  "is_anomaly": true,
  "detected_class": "Fighting",
  "confidence": 0.85,
  "timestamp": "2025-09-01T12:00:00Z",
  "alerts_generated": [
    {
      "alert_id": 1,
      "type": "Fighting",
      "confidence": 0.85,
      "frame_number": 32,
      "timestamp": "2025-09-01T12:00:00Z"
    }
  ],
  "video_url": "https://storage.blob.core.windows.net/...",
  "location": "Main Campus Entrance"
}
```

### 3. Complete Video Processing Workflow
```http
POST /api/process/video-complete
```

**Headers:**

- `Content-Type: application/json`

**Request Body:**
```json
{
  "video_data": "data:video/mp4;base64,{base64_encoded_video}",
  "camera_id": 1,
  "location": "Main Campus Entrance"
}
```

**Response:**
```json
{
  "video_id": "uuid-string",
  "camera_id": 1,
  "is_anomaly": true,
  "detected_class": "Fighting",
  "confidence": 0.85,
  "timestamp": "2025-09-01T12:00:00Z",
  "alerts_generated": [
    {
      "alert_id": 1,
      "type": "Fighting",
      "confidence": 0.85,
      "frame_number": 32,
      "timestamp": "2025-09-01T12:00:00Z"
    }
  ],
  "video_url": "https://storage.blob.core.windows.net/...",
  "location": "Main Campus Entrance",
  "upload_info": {
    "blob_name": "uuid.mp4",
    "video_id": "uuid-string"
  }
}
```

## Video Processing Workflow

The complete video processing workflow follows these steps:

1. **Video Upload**: User uploads video (base64 encoded) via API
2. **Azure Storage**: Video is stored in Azure Blob Storage with SAS URL
3. **Download**: Modal infrastructure downloads video from Azure
4. **Frame Extraction**: Video is processed frame by frame
5. **Anomaly Detection**: AI model analyzes frames in chunks of 16
6. **Alert Generation**: Alerts are created for detected anomalies
7. **Results**: Complete analysis results are returned to user

## Detection Classes

The system can detect the following anomaly classes:
- `Abuse`
- `Arrest` 
- `Arson`
- `Assault`
- `Burglary`
- `Explosion`
- `Fighting`
- `Normal_Videos_for_Event_Recognition`
- `RoadAccidents`
- `Robbery`
- `Shooting`
- `Shoplifting`
- `Stealing`
- `Vandalism`

## Usage Examples

### Python Example - Complete Workflow
```python
import requests
import base64

# Upload and process video
with open('video.mp4', 'rb') as f:
    video_data = base64.b64encode(f.read()).decode()

response = requests.post(
    'https://your-app.modal.run/api/process/video-complete',
    json={
        'video_data': f'data:video/mp4;base64,{video_data}',
        'camera_id': 1,
        'location': 'Main Campus'
    },
    headers={'Authorization': 'your-api-key'}
)

result = response.json()
print(f"Anomaly detected: {result['is_anomaly']}")
print(f"Class: {result['detected_class']}")
print(f"Confidence: {result['confidence']}")
print(f"Alerts generated: {len(result['alerts_generated'])}")
```

### JavaScript Example
```javascript
async function uploadAndProcessVideo(videoFile) {
    const base64 = await fileToBase64(videoFile);
    
    const response = await fetch('/api/process/video-complete', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'Authorization': 'your-api-key'
        },
        body: JSON.stringify({
            video_data: base64,
            camera_id: 1,
            location: 'Test Location'
        })
    });
    
    return await response.json();
}

function fileToBase64(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.readAsDataURL(file);
        reader.onload = () => resolve(reader.result);
        reader.onerror = error => reject(error);
    });
}
```

## Testing

Deploy and test using Modal:
```bash
# Deploy the application
modal deploy modal_app.py

# Test basic endpoints
modal run modal_app.py::test

# Test video processing workflow
modal run modal_app.py::test_video_processing
```

## HTML Test Interface

Use the provided `video_upload_test.html` file to test the video upload and processing functionality through a web interface.

## Error Responses

### 401 Unauthorized
```json
{
  "detail": "API key is missing"
}
```

### 400 Bad Request
```json
{
  "detail": "Invalid request parameters"
}
```

### 500 Internal Server Error
```json
{
  "detail": "Error message describing the issue"
}
```
