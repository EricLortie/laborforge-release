# UI Components Development

This document covers UI component development using Storybook for isolated testing and Chromatic for visual regression.

## Overview

LaborForge uses Storybook for component development and Chromatic for visual regression testing.

### Architecture

```
Component → Storybook Stories → Chromatic Visual Tests
     ↓              ↓                    ↓
   Development  Documentation     Regression Detection
```

## Storybook Setup

### Configuration

1. **Dependencies**: Installed via `frontend/package.json`:
   - `@storybook/react@^7.6.0`
   - `@storybook/react-vite@^7.6.0`
   - `@storybook/addon-essentials@^7.6.0`
   - `chromatic@^8.0.0`

2. **Configuration Files**:
   - `.storybook/main.ts`: Storybook configuration
   - `.storybook/preview.ts`: Preview settings and decorators
   - `.storybook/theme.ts`: Theme configuration

### Project Structure

```
frontend/src/
├── components/
│   ├── ComponentName.tsx
│   ├── ComponentName.stories.tsx    # Stories
│   └── ...
├── .storybook/
│   ├── main.ts
│   ├── preview.ts
│   ├── theme.ts
│   └── mocks/                      # Mock data
└── .storybook/
    ├── test-utils.tsx              # Helper utilities
    └── mocks/
        ├── mockAgents.ts
        ├── mockConversations.ts
        └── ...
```

## Writing Stories

### Basic Story Structure

```typescript
// ComponentName.stories.tsx
import type { Meta, StoryObj } from '@storybook/react';
import { ComponentName } from './ComponentName';
import { withProviders } from '../../.storybook/test-utils';

const meta = {
  title: 'Category/ComponentName',
  component: ComponentName,
  decorators: [withProviders],
  parameters: {
    layout: 'padded',
    docs: {
      description: {
        component: 'Brief component description',
      },
    },
  },
  argTypes: {
    // Control definitions
    variant: {
      control: { type: 'select' },
      options: ['primary', 'secondary'],
    },
  },
} satisfies Meta<typeof ComponentName>;

export default meta;
type Story = StoryObj<typeof meta>;

// Default story
export const Default: Story = {
  args: {
    // Default props
    label: 'Click me',
    onClick: () => console.log('Clicked'),
  },
};

// Variant stories
export const Primary: Story = {
  args: {
    ...Default.args,
    variant: 'primary',
  },
};

export const Disabled: Story = {
  args: {
    ...Default.args,
    disabled: true,
  },
};
```

### Story Variants

#### 1. Default State
```typescript
export const Default: Story = {
  args: { /* minimal required props */ },
};
```

#### 2. State Variations
```typescript
export const Loading: Story = {
  args: { loading: true },
};

export const Error: Story = {
  args: { error: 'Something went wrong' },
};
```

#### 3. Size/Content Variations
```typescript
export const Small: Story = {
  args: { size: 'small' },
};

export const WithLongContent: Story = {
  args: {
    title: 'Very long title that should wrap or truncate appropriately',
  },
};
```

#### 4. Interaction States
```typescript
export const Hover: Story = {
  args: { /* base args */ },
  parameters: {
    pseudo: { hover: true },
  },
};
```

### Advanced Story Patterns

#### With Mock Data
```typescript
import { mockAgents } from '../../.storybook/mocks/mockAgents';

export const WithData: Story = {
  args: {
    agents: mockAgents,
  },
};
```

#### With Custom Decorators
```typescript
const CustomDecorator = (Story: React.ComponentType) => (
  <div style={{ padding: '20px', backgroundColor: '#f5f5f5' }}>
    <Story />
  </div>
);

export const InContainer: Story = {
  args: { /* args */ },
  decorators: [CustomDecorator],
};
```

#### With Query Integration
```typescript
export const WithQuery: Story = {
  args: { /* args */ },
  parameters: {
    mockData: [
      {
        url: '/api/agents',
        method: 'GET',
        status: 200,
        response: mockAgents,
      },
    ],
  },
};
```

## Mock Data Management

### Creating Mocks

```typescript
// frontend/src/.storybook/mocks/mockData.ts
export const mockUsers = [
  {
    id: '1',
    name: 'John Doe',
    email: 'john@example.com',
    avatar: 'https://via.placeholder.com/40',
  },
];

export const mockApiResponse = {
  success: true,
  data: mockUsers,
  meta: { total: 1, page: 1 },
};
```

### Using Mocks in Stories

```typescript
import { mockUsers } from '../../.storybook/mocks/mockUsers';

export const WithUsers: Story = {
  args: {
    users: mockUsers,
  },
};
```

### API Mocking

```typescript
// For components using TanStack Query
export const WithApiData: Story = {
  parameters: {
    mockData: [
      {
        url: '/api/users',
        method: 'GET',
        status: 200,
        response: mockUsers,
      },
    ],
  },
};
```

## Test Utilities

### Provider Wrappers

```typescript
// frontend/src/.storybook/test-utils.tsx
export const withProviders = (Story: React.ComponentType) => (
  <QueryClientProvider client={queryClient}>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <BrowserRouter>
        <Story />
      </BrowserRouter>
    </ThemeProvider>
  </QueryClientProvider>
);
```

### Helper Functions

```typescript
export const createMockProps = <T extends Record<string, any>>(
  defaults: Partial<T> = {}
): T => ({
  onClick: () => {},
  onChange: () => {},
  loading: false,
  error: null,
  ...defaults,
});
```

## Chromatic Visual Testing

### Configuration

```typescript
// .storybook/chromatic.config.ts
import { defineConfig } from 'chromatic';

export default defineConfig({
  projectToken: process.env.CHROMATIC_PROJECT_TOKEN,
  viewports: [320, 768, 1024, 1440],
  diffThreshold: 0.1,
  delay: 1000,
});
```

### Running Tests

```bash
# Local development
npm run storybook

# Chromatic deployment
npm run chromatic

# Specific modes
npm run chromatic -- --mode=full-regression
npm run chromatic -- --mode=quick
```

### Viewport Testing

```typescript
export const Mobile: Story = {
  args: { /* args */ },
  parameters: {
    viewport: {
      defaultViewport: 'mobile1',
    },
  },
};
```

### Interaction Testing

```typescript
export const WithInteractions: Story = {
  args: { /* args */ },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const button = canvas.getByRole('button');
    await userEvent.click(button);
    await expect(canvas.getByText('Clicked!')).toBeInTheDocument();
  },
};
```

## Component Documentation

### Story Descriptions

```typescript
const meta = {
  title: 'UI/Button',
  component: Button,
  parameters: {
    docs: {
      description: {
        component: 'A versatile button component with multiple variants and states.',
      },
    },
  },
};
```

### Prop Documentation

```typescript
argTypes: {
  variant: {
    description: 'The button style variant',
    control: { type: 'select' },
    options: ['primary', 'secondary', 'outline'],
    table: {
      defaultValue: { summary: 'primary' },
    },
  },
  size: {
    description: 'The button size',
    control: { type: 'radio' },
    options: ['small', 'medium', 'large'],
  },
}
```

### Usage Examples

```typescript
// Stories can show usage patterns
export const InForm: Story = {
  render: () => (
    <form>
      <TextField label="Name" />
      <Button type="submit">Submit</Button>
    </form>
  ),
};
```

## Best Practices

### 1. Story Organization

- **Logical Grouping**: Group related stories together
- **Progressive Enhancement**: Start simple, add complexity
- **Realistic Data**: Use realistic mock data
- **Edge Cases**: Include error states and edge cases

### 2. Performance

- **Lazy Loading**: Use dynamic imports for heavy components
- **Mock Efficiency**: Keep mocks lightweight
- **Story Limits**: Limit stories per component (max 10-15)

### 3. Consistency

- **Naming Convention**: `ComponentName.stories.tsx`
- **ArgTypes**: Define controls for interactive props
- **Decorators**: Use consistent provider setup
- **Documentation**: Include usage examples and notes

### 4. Testing Strategy

- **Visual Coverage**: Test all variants and states
- **Interaction Testing**: Include user interaction flows
- **Responsive Design**: Test across viewports
- **Accessibility**: Verify a11y compliance

## Integration with Development

### Component-Driven Development

1. **Create Component**: Implement the component
2. **Write Stories**: Document all variants and states
3. **Visual Testing**: Run Chromatic to catch regressions
4. **Refactor Safely**: Stories provide safety net for changes

### CI/CD Integration

```yaml
# .github/workflows/chromatic.yml
name: 'Chromatic'
on: push

jobs:
  chromatic-deployment:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: npm install
      - run: npm run chromatic -- --auto-accept-changes=main
```

### Collaboration

- **Design System**: Stories serve as living documentation
- **Component Library**: Easy to browse and test components
- **Review Process**: Visual diffs aid in PR reviews
- **Developer Experience**: Isolated testing without full app setup

## Troubleshooting

### Common Issues

1. **Story Not Loading**
   - Check import paths
   - Verify component exports
   - Check for TypeScript errors

2. **Visual Diffs**
   - Review Chromatic diff carefully
   - Check for intentional vs. accidental changes
   - Update baselines when needed

3. **Performance Issues**
   - Use lazy loading for heavy components
   - Optimize mock data
   - Limit story complexity

### Debug Tools

```typescript
// Debug story rendering
export const Debug: Story = {
  render: (args) => {
    console.log('Story args:', args);
    return <Component {...args} />;
  },
};
```

## Migration from Existing Tests

### Converting Existing Tests

1. **Identify Components**: Find components with existing tests
2. **Extract Stories**: Convert test cases to stories
3. **Add Visual Tests**: Use Chromatic for visual regression
4. **Maintain Unit Tests**: Keep logic tests separate

### Coexistence Strategy

- **Unit Tests**: Test component logic with Jest/React Testing Library
- **Stories**: Document and visually test component variants
- **E2E Tests**: Test full user flows with Playwright
- **Visual Tests**: Catch UI regressions with Chromatic

## Performance Optimization

### Story Loading

```typescript
// Lazy load heavy components
const HeavyComponent = lazy(() => import('./HeavyComponent'));

export const WithHeavyComponent: Story = {
  render: () => (
    <Suspense fallback={<div>Loading...</div>}>
      <HeavyComponent />
    </Suspense>
  ),
};
```

### Bundle Size

```typescript
// Only include necessary addons
addons: [
  '@storybook/addon-essentials', // Includes most needed addons
  // Add specific addons as needed
],
```

### Build Optimization

```typescript
// .storybook/main.ts
viteFinal: async (config) => {
  return {
    ...config,
    build: {
      ...config.build,
      rollupOptions: {
        ...config.build?.rollupOptions,
        output: {
          manualChunks: {
            vendor: ['react', 'react-dom'],
            mui: ['@mui/material', '@mui/icons-material'],
          },
        },
      },
    },
  };
};
```

## Accessibility Testing

### A11y Addon

```typescript
// .storybook/main.ts
addons: [
  '@storybook/addon-a11y', // Accessibility testing
],
```

### A11y Stories

```typescript
export const Accessible: Story = {
  args: { /* accessible props */ },
  parameters: {
    a11y: {
      element: '#storybook-root',
      config: {
        rules: [
          { id: 'color-contrast', enabled: true },
        ],
      },
    },
  },
};
```

## Advanced Patterns

### Story Templates

```typescript
const Template: Story = {
  render: (args) => <Component {...args} />,
};

export const Primary = Template.bind({});
Primary.args = { variant: 'primary' };
```

### Dynamic Stories

```typescript
const sizes = ['small', 'medium', 'large'];

export const Sizes: Story = {
  render: () => (
    <div>
      {sizes.map(size => (
        <Component key={size} size={size} />
      ))}
    </div>
  ),
};
```

### Theme Switching

```typescript
export const DarkTheme: Story = {
  args: { /* args */ },
  parameters: {
    theme: 'dark',
  },
};
```

This comprehensive approach ensures components are well-documented, tested, and maintainable throughout the development lifecycle.

