import React, { useCallback, useEffect, useRef, useState } from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Box,
  Button,
  CircularProgress,
  Typography,
  alpha
} from '@mui/material'
import { getAgentAvatar, type AvatarConfig } from '../../services/avatarApi'
import { ModelRegistry } from '../../services/live2dModelRegistry'
import type { Live2DLoadingState } from '../../types/live2d'
/**
 * Live2D Avatar Canvas Component
 *
 * Renders Live2D models using PixiJS v7 and pixi-live2d-display.
 * Supports audio-driven lip sync and expression changes.
 *
 * Compatible with:
 * - pixi.js ^7.4.2
 * - pixi-live2d-display ^0.4.0
 *
 * Note: This component only supports Cubism 3/4 models (.model3.json).
 * The "Cubism 2 runtime not found" warning is suppressed as we don't
 * include the deprecated live2d.min.js runtime.
 */



export interface Live2DAvatarCanvasProps {
  agentId: number
  ecosystemId?: number
  audioElement?: HTMLAudioElement
  width?: number
  height?: number
  expression?: string
  currentExpression?: string
  onModelLoaded?: () => void
  onError?: (error: Error) => void
  /** Override avatar config (for preview/testing) */
  avatarConfig?: AvatarConfig
  /** Trigger refresh when this changes */
  refreshTrigger?: number
  /** Debug mode - shows model info */
  debugMode?: boolean
  /** Fit to container instead of using fixed dimensions */
  fitToContainer?: boolean
}

export default function Live2DAvatarCanvas({
  agentId,
  ecosystemId,
  audioElement,
  width = 400,
  height = 600,
  expression,
  currentExpression,
  onModelLoaded,
  onError,
  avatarConfig: avatarConfigProp,
  refreshTrigger = 0,
  debugMode = false,
  fitToContainer = false,
}: Live2DAvatarCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const appRef = useRef<any>(null)
  const modelRef = useRef<any>(null)
  const audioContextRef = useRef<AudioContext | null>(null)
  const analyserRef = useRef<AnalyserNode | null>(null)
  const sourceRef = useRef<MediaElementAudioSourceNode | null>(null)
  const animationFrameRef = useRef<number | null>(null)

  const [loadingState, setLoadingState] = useState<Live2DLoadingState>({ status: 'idle' })
  const [avatarConfig, setAvatarConfig] = useState<AvatarConfig | null>(avatarConfigProp || null)
  const [containerSize, setContainerSize] = useState({ width, height })
  const [modelInfo, setModelInfo] = useState<string>('')

  const effectiveExpression = expression || currentExpression || 'neutral'

  // Handle container resize
  useEffect(() => {
    if (!fitToContainer || !containerRef.current) return

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width: w, height: h } = entry.contentRect
        if (w > 0 && h > 0) {
          setContainerSize({ width: w, height: h })
        }
      }
    })

    observer.observe(containerRef.current)
    return () => observer.disconnect()
  }, [fitToContainer])

  // Load avatar config from API if not provided
  useEffect(() => {
    if (avatarConfigProp) {
      setAvatarConfig(avatarConfigProp)
      return
    }

    if (!agentId || !ecosystemId) return

    const loadConfig = async () => {
      try {
        const avatar = await getAgentAvatar(agentId, ecosystemId)
        if (avatar?.avatar_config) {
          setAvatarConfig(avatar.avatar_config)
        }
      } catch (err) {
        // Silently fail - will use default model
        console.debug('No avatar config found, using defaults')
      }
    }

    loadConfig()
  }, [agentId, ecosystemId, avatarConfigProp])

  // Cleanup function
  const cleanup = useCallback(() => {
    if (animationFrameRef.current) {
      cancelAnimationFrame(animationFrameRef.current)
      animationFrameRef.current = null
    }
    if (appRef.current) {
      try {
        appRef.current.destroy(true, { children: true, texture: true })
      } catch (e) {
        console.debug('App cleanup error:', e)
      }
      appRef.current = null
    }
    modelRef.current = null
  }, [])

  // Initialize PixiJS and load model
  const initializeLive2D = useCallback(async () => {
    if (!canvasRef.current) return

    cleanup()
    setLoadingState({ status: 'loading' })
    setModelInfo('')

    // Suppress Cubism 2 warning for entire initialization
    // (pixi-live2d-display logs this when live2d.min.js isn't loaded, but we only use Cubism 3/4 models)
    // The library may log via console.warn, console.log, or console.error depending on version
    const originalWarn = console.warn
    const originalLog = console.log
    const originalError = console.error
    const isCubism2Message = (msg: string) =>
      msg.includes('Cubism 2') || msg.includes('live2d.min.js') || msg.includes('Could not find Cubism')

    console.warn = (...args: any[]) => {
      const msg = args[0]?.toString() || ''
      if (isCubism2Message(msg)) return
      originalWarn.apply(console, args)
    }
    console.log = (...args: any[]) => {
      const msg = args[0]?.toString() || ''
      if (isCubism2Message(msg)) return
      originalLog.apply(console, args)
    }
    console.error = (...args: any[]) => {
      const msg = args[0]?.toString() || ''
      if (isCubism2Message(msg)) return
      originalError.apply(console, args)
    }

    try {
      // Dynamic imports for code splitting
      const PIXI = await import('pixi.js')
      const { Live2DModel } = await import('pixi-live2d-display')

      // Register the Ticker for auto-updates
      Live2DModel.registerTicker(PIXI.Ticker)

      // Determine canvas size
      const canvasWidth = fitToContainer ? containerSize.width : width
      const canvasHeight = fitToContainer ? containerSize.height : height

      // Create PIXI application
      const app = new PIXI.Application({
        view: canvasRef.current,
        width: canvasWidth,
        height: canvasHeight,
        backgroundColor: avatarConfig?.live2d?.backgroundColor
          ? parseInt(avatarConfig.live2d.backgroundColor.replace('#', ''), 16)
          : 0x1a1a2e,
        resolution: window.devicePixelRatio || 1,
        autoDensity: true,
        antialias: true,
      })

      appRef.current = app

      // Select model URL
      let modelUrl: string
      let modelName: string = 'Unknown'

      if (avatarConfig?.live2d?.customModelUrl) {
        modelUrl = avatarConfig.live2d.customModelUrl
        modelName = 'Custom Model'
      } else if (avatarConfig?.live2d?.modelId) {
        const registeredModel = ModelRegistry.getById(avatarConfig.live2d.modelId)
        if (registeredModel) {
          modelUrl = registeredModel.modelUrl
          modelName = registeredModel.name
        } else {
          const defaultModel = ModelRegistry.getDefault()
          modelUrl = defaultModel.modelUrl
          modelName = defaultModel.name
        }
      } else if (avatarConfig?.live2d?.preferences || avatarConfig?.avatarPreferences) {
        const prefs = avatarConfig?.live2d?.preferences || avatarConfig?.avatarPreferences
        const selection = ModelRegistry.select(prefs)
        modelUrl = selection.model.modelUrl
        modelName = selection.model.name
        console.log('Live2D model auto-selection:', selection.reason)
      } else {
        const defaultModel = ModelRegistry.getDefault()
        modelUrl = defaultModel.modelUrl
        modelName = defaultModel.name
      }

      setModelInfo(`Loading: ${modelName}`)

      // Load the model
      const model = await Live2DModel.from(modelUrl, {
        autoInteract: false,
        autoUpdate: true,
      })

      modelRef.current = model

      // Calculate scale to fit model in canvas
      const modelWidth = model.width
      const modelHeight = model.height
      const scaleX = (canvasWidth * 0.8) / modelWidth
      const scaleY = (canvasHeight * 0.9) / modelHeight
      const baseScale = Math.min(scaleX, scaleY)

      // Apply user-configured scale multiplier
      const userScale = avatarConfig?.live2d?.scale ?? 1.0
      const finalScale = baseScale * userScale

      model.scale.set(finalScale)

      // Position model in center-bottom
      const posX = avatarConfig?.live2d?.position?.x ?? 0.5
      const posY = avatarConfig?.live2d?.position?.y ?? 0.8
      model.x = canvasWidth * posX
      model.y = canvasHeight * posY

      // Set anchor to bottom-center for natural positioning
      model.anchor.set(0.5, 0.9)

      // Add to stage
      app.stage.addChild(model)

      // Start idle motion if available
      if (avatarConfig?.live2d?.idleMotion?.enabled !== false) {
        const motionGroup = avatarConfig?.live2d?.idleMotion?.motionGroup || 'idle'
        try {
          // Try different motion group names
          const motionGroups = [motionGroup, 'Idle', 'idle', 'TapBody', 'tap_body']
          for (const group of motionGroups) {
            try {
              await model.motion(group)
              break
            } catch {
              continue
            }
          }
        } catch (e) {
          console.debug('No idle motion available')
        }
      }

      setModelInfo(`Model: ${modelName}`)
      setLoadingState({ status: 'loaded', model })
      onModelLoaded?.()
    } catch (err) {
      const error = err instanceof Error ? err : new Error('Failed to load Live2D model')
      console.error('Live2D initialization error:', error)
      setLoadingState({ status: 'error', error })
      // Filter out Cubism 2 warning if it somehow appears as an error
      const errorMsg = error.message.includes('Cubism 2') || error.message.includes('live2d.min.js')
        ? 'Model format not supported. Use a Cubism 3/4 model.'
        : error.message
      setModelInfo(`Error: ${errorMsg}`)
      onError?.(error)
    } finally {
      // Restore original console methods
      console.warn = originalWarn
      console.log = originalLog
      console.error = originalError
    }
  }, [
    avatarConfig,
    containerSize,
    width,
    height,
    fitToContainer,
    cleanup,
    onModelLoaded,
    onError,
  ])

  // Initialize when ready
  useEffect(() => {
    initializeLive2D()
    return cleanup
  }, [initializeLive2D, cleanup, refreshTrigger])

  // Resize handler
  useEffect(() => {
    if (!appRef.current || !modelRef.current || loadingState.status !== 'loaded') return

    const canvasWidth = fitToContainer ? containerSize.width : width
    const canvasHeight = fitToContainer ? containerSize.height : height

    appRef.current.renderer.resize(canvasWidth, canvasHeight)

    // Reposition model
    const posX = avatarConfig?.live2d?.position?.x ?? 0.5
    const posY = avatarConfig?.live2d?.position?.y ?? 0.8
    modelRef.current.x = canvasWidth * posX
    modelRef.current.y = canvasHeight * posY
  }, [containerSize, width, height, fitToContainer, loadingState, avatarConfig])

  // Audio analysis for lip sync
  useEffect(() => {
    if (!modelRef.current || loadingState.status !== 'loaded' || !audioElement) return

    const setupAudioAnalysis = () => {
      try {
        if (!audioContextRef.current) {
          audioContextRef.current = new AudioContext()
        }
        const audioContext = audioContextRef.current

        if (audioContext.state === 'suspended') {
          audioContext.resume()
        }

        const analyser = audioContext.createAnalyser()
        analyser.fftSize = 256
        analyser.smoothingTimeConstant = 0.8
        analyserRef.current = analyser

        if (!sourceRef.current) {
          sourceRef.current = audioContext.createMediaElementSource(audioElement)
        }
        sourceRef.current.connect(analyser)
        analyser.connect(audioContext.destination)

        const dataArray = new Uint8Array(analyser.frequencyBinCount)
        const sensitivity = avatarConfig?.live2d?.lipSyncSensitivity ?? 1.0
        const smoothing = avatarConfig?.live2d?.lipSyncSmoothing ?? 0.5

        let lastMouthValue = 0

        const updateLipSync = () => {
          if (!analyserRef.current || !modelRef.current) return

          analyserRef.current.getByteFrequencyData(dataArray)

          // Calculate RMS volume
          let sum = 0
          for (let i = 0; i < dataArray.length; i++) {
            sum += dataArray[i] * dataArray[i]
          }
          const rms = Math.sqrt(sum / dataArray.length) / 255

          // Apply sensitivity and smoothing
          const targetMouth = Math.min(1, rms * 2.5 * sensitivity)
          const smoothedMouth = lastMouthValue + (targetMouth - lastMouthValue) * (1 - smoothing)
          lastMouthValue = smoothedMouth

          // Apply to model parameters
          try {
            const model = modelRef.current
            const coreModel = model.internalModel?.coreModel
            if (coreModel) {
              // Try different parameter names used by various models
              const mouthParams = ['ParamMouthOpenY', 'PARAM_MOUTH_OPEN_Y', 'ParamMouthOpen']
              for (const param of mouthParams) {
                try {
                  const paramIndex = coreModel.getParameterIndex(param)
                  if (paramIndex >= 0) {
                    coreModel.setParameterValueByIndex(paramIndex, smoothedMouth)
                    break
                  }
                } catch {
                  continue
                }
              }
            }
          } catch (e) {
            // Parameter might not exist
          }

          animationFrameRef.current = requestAnimationFrame(updateLipSync)
        }

        updateLipSync()
      } catch (err) {
        console.error('Failed to setup audio analyser:', err)
      }
    }

    const handlePlay = () => setupAudioAnalysis()
    const handlePause = () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current)
        animationFrameRef.current = null
      }
    }

    audioElement.addEventListener('play', handlePlay)
    audioElement.addEventListener('pause', handlePause)
    audioElement.addEventListener('ended', handlePause)

    if (!audioElement.paused) {
      setupAudioAnalysis()
    }

    return () => {
      audioElement.removeEventListener('play', handlePlay)
      audioElement.removeEventListener('pause', handlePause)
      audioElement.removeEventListener('ended', handlePause)
      handlePause()
    }
  }, [audioElement, loadingState, avatarConfig])

  // Apply expression changes
  useEffect(() => {
    if (!modelRef.current || loadingState.status !== 'loaded') return

    const model = modelRef.current

    // Map semantic expression to model expression
    const expressionMap = avatarConfig?.live2d?.expressionMap || {
      neutral: 'f00',
      happy: 'f02',
      sad: 'f04',
      angry: 'f05',
      surprised: 'f06',
      thinking: 'f01',
      speaking: 'f00',
    }

    const mappedExpression = expressionMap[effectiveExpression] || effectiveExpression

    try {
      model.expression(mappedExpression)
    } catch {
      // Expression might not exist
    }
  }, [effectiveExpression, loadingState, avatarConfig])

  // Calculate dimensions
  const displayWidth = fitToContainer ? '100%' : width
  const displayHeight = fitToContainer ? '100%' : height

  if (loadingState.status === 'error') {
    return (
      <Box
        ref={containerRef}
        sx={{
          width: displayWidth,
          height: displayHeight,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          bgcolor: alpha('#ef4444', 0.1),
          borderRadius: 2,
          border: '1px dashed',
          borderColor: alpha('#ef4444', 0.3),
          p: 2,
        }}
      >
        <AgentIcon sx={{ fontSize: 60, color: alpha('#ef4444', 0.5), mb: 2 }} />
        <Typography variant="body2" color="error" textAlign="center">
          Failed to Load Live2D Avatar
        </Typography>
        <Typography variant="caption" color="text.secondary" textAlign="center" sx={{ mt: 1 }}>
          {loadingState.error.message.includes('Cubism 2') || loadingState.error.message.includes('live2d.min.js')
            ? 'Model format not supported. Please use a Cubism 3/4 model (.model3.json).'
            : loadingState.error.message}
        </Typography>
        <Button
          size="small"
          startIcon={<RefreshIcon />}
          onClick={() => initializeLive2D()}
          sx={{ mt: 2 }}
        >
          Retry
        </Button>
      </Box>
    )
  }

  return (
    <Box
      ref={containerRef}
      sx={{
        width: displayWidth,
        height: displayHeight,
        position: 'relative',
        borderRadius: 2,
        overflow: 'hidden',
        bgcolor: avatarConfig?.live2d?.backgroundColor || '#1a1a2e',
      }}
    >
      <canvas
        ref={canvasRef}
        style={{
          width: '100%',
          height: '100%',
          display: loadingState.status === 'loaded' ? 'block' : 'none',
        }}
      />

      {loadingState.status === 'loading' && (
        <Box
          sx={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            bgcolor: alpha('#1a1a2e', 0.9),
          }}
        >
          <CircularProgress size={40} sx={{ color: '#6366f1' }} />
          <Typography variant="caption" color="text.secondary" sx={{ mt: 2 }}>
            {modelInfo || 'Loading Live2D Model...'}
          </Typography>
        </Box>
      )}

      {loadingState.status === 'idle' && (
        <Box
          sx={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <AgentIcon sx={{ fontSize: 60, color: alpha('#6366f1', 0.5), mb: 2 }} />
          <Typography variant="caption" color="text.secondary">
            Select a model to preview
          </Typography>
        </Box>
      )}

      {debugMode && loadingState.status === 'loaded' && modelInfo && (
        <Box
          sx={{
            position: 'absolute',
            bottom: 8,
            left: 8,
            right: 8,
            bgcolor: alpha('#000', 0.7),
            px: 1,
            py: 0.5,
            borderRadius: 1,
          }}
        >
          <Typography variant="caption" sx={{ color: '#fff', fontFamily: 'monospace' }}>
            {modelInfo}
          </Typography>
        </Box>
      )}
    </Box>
  )
}
