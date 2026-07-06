import { useCallback, useState } from 'react'
import html2canvas from 'html2canvas'
/**
 * Hook for capturing screenshots of the current page
 * Uses html2canvas for browser-based screenshot capture
 */



export interface ScreenshotResult {
  dataUrl: string
  blob: Blob
  width: number
  height: number
}

export function useScreenshotCapture() {
  const [isCapturing, setIsCapturing] = useState(false)
  const [screenshot, setScreenshot] = useState<ScreenshotResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  const capture = useCallback(async (hideSelector?: string): Promise<ScreenshotResult | null> => {
    setIsCapturing(true)
    setError(null)

    try {
      // Temporarily hide specified elements (like the bug report overlay)
      const hiddenElements: HTMLElement[] = []
      if (hideSelector) {
        document.querySelectorAll<HTMLElement>(hideSelector).forEach((el) => {
          if (el.style.visibility !== 'hidden') {
            el.style.visibility = 'hidden'
            hiddenElements.push(el)
          }
        })
      }

      // Wait a tick for UI to update
      await new Promise((resolve) => setTimeout(resolve, 100))

      const canvas = await html2canvas(document.body, {
        useCORS: true,
        allowTaint: true,
        logging: false,
        // Limit image size for performance
        scale: Math.min(window.devicePixelRatio, 2),
        windowWidth: document.documentElement.scrollWidth,
        windowHeight: document.documentElement.scrollHeight,
      })

      // Restore hidden elements
      hiddenElements.forEach((el) => {
        el.style.visibility = ''
      })

      // Convert to JPEG for smaller file size
      const dataUrl = canvas.toDataURL('image/jpeg', 0.85)

      // Convert to blob
      const response = await fetch(dataUrl)
      const blob = await response.blob()

      const result: ScreenshotResult = {
        dataUrl,
        blob,
        width: canvas.width,
        height: canvas.height,
      }

      setScreenshot(result)
      return result
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to capture screenshot'
      setError(message)
      console.error('Screenshot capture failed:', err)
      return null
    } finally {
      setIsCapturing(false)
    }
  }, [])

  const clearScreenshot = useCallback(() => {
    setScreenshot(null)
    setError(null)
  }, [])

  return {
    capture,
    clearScreenshot,
    screenshot,
    isCapturing,
    error,
  }
}
