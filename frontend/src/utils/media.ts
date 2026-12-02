/**
 * Picture crops. The OCR result points at `/media/{job_id}/picture_N.png` on the OCR service, which
 * needs the API key; the browser loads it through the platform's proxy instead
 * (`GET /api/ocr/media/{job_id}/{filename}`, backend/app/routes/ocr.py). Anything that is not exactly
 * that shape is ignored, so a result can never make the browser load an arbitrary URL.
 */
import { API_BASE_URL } from '../services/api'

const IMAGE_URL = /^\/media\/([A-Za-z0-9_-]{1,100})\/(picture_\d{1,4}\.png)$/

export function mediaUrl(imageUrl: string | null | undefined, base = API_BASE_URL): string | null {
  const match = IMAGE_URL.exec(imageUrl ?? '')
  return match ? `${base}/ocr/media/${match[1]}/${match[2]}` : null
}
