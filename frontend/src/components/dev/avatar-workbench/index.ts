/**
 * Avatar workbench public surface.
 *
 * The components live under `components/dev/` because they're a dev
 * tool, not a product surface. The page route in
 * `pages/dev/AvatarWorkbenchPage` is the only consumer.
 */
export { AudioSourceCard } from './AudioSourceCard'
export { CanvasStageCard } from './CanvasStageCard'
export { TelemetryCard, type TelemetryHandle } from './TelemetryCard'
export { useWorkbenchAudio } from './useWorkbenchAudio'
export { WORKBENCH_FACE_DEFINITION, buildWorkbenchAvatar } from './sampleFaceDefinition'
