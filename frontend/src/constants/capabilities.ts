
// src/constants/capabilities.ts

export type CapabilityKey =
  | 'text_generation'
  | 'reasoning'
  | 'retrieval'
  | 'embed'
  | 'summarization'
  | 'write'
  | 'reflect'
  | 'schedule'
  | 'comment'
  // …and any others you’ll need

export const CAPABILITY_CATEGORIES: {
  label: string
  options: { key: CapabilityKey; label: string }[]
}[] = [
  {
    label: 'Core LLM Tasks',
    options: [
      { key: 'text_generation', label: 'Text generation' },
      { key: 'reasoning',       label: 'Reasoning'       },
      { key: 'summarization',   label: 'Summarization'   },
      { key: 'write',           label: 'Write'           },
      { key: 'reflect',         label: 'Reflect'         },
    ],
  },
  {
    label: 'Retrieval & Embedding',
    options: [
      { key: 'retrieval',       label: 'Vector search'   },
      { key: 'embed',           label: 'Embedding'       },
    ],
  },
  {
    label: 'Meta & System',
    options: [
      { key: 'schedule',        label: 'Scheduling'      },
      { key: 'comment',         label: 'Commenting'      },
    ],
  },
  // …add more categories as needed…
]
