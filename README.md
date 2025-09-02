# Campus Safety Monitor

AI-powered campus safety monitoring system using computer vision and anomaly detection.

## Environment Setup

### Required Environment Variables

Create a `.env` file in the root directory with the following variables:

```env
# Hugging Face token for accessing models
HF_TOKEN=your_hugging_face_token_here

# Azure Storage (if using Azure deployment)
AZURE_STORAGE_ACCOUNT_NAME=your_account_name
AZURE_STORAGE_KEY=your_storage_key
AZURE_BLOB_ENDPOINT=your_blob_endpoint
```

### Local Development

1. Clone the repository
2. Create a `.env` file with your tokens (see above)
3. Install dependencies: `pip install -r requirements.txt`
4. Run the application: `python main.py`

### Security Notes

- Never commit your `.env` file or hardcoded tokens
- The `.env` file is already included in `.gitignore`
- Use environment variables for all sensitive configuration

## Features

- Real-time video anomaly detection
- Multi-camera support
- Web dashboard for monitoring
- Alert system for detected anomalies

## API Documentation

See `API_DOCUMENTATION.md` for detailed API usage.
