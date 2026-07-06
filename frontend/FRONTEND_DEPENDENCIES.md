# Frontend Dependencies

## Required npm Packages for Agent Output Component

The following npm packages are required for the enhanced markdown rendering component:

```json
{
  "dependencies": {
    "remark-gfm": "^4.0.0",
    "remark-breaks": "^4.0.0",
    "rehype-sanitize": "^6.0.0"
  }
}
```

### Installation

These packages should be added to `frontend/package.json` and installed via:

```bash
docker exec -it frontend-1 npm install remark-gfm remark-breaks rehype-sanitize
```

Or if running locally:

```bash
cd frontend
npm install remark-gfm remark-breaks rehype-sanitize
```

### Package Descriptions

- **remark-gfm**: GitHub Flavored Markdown support (tables, task lists, strikethrough, autolinks)
- **remark-breaks**: Better line break handling (treats single line breaks as `<br>`)
- **rehype-sanitize**: HTML sanitization for security (prevents XSS attacks)

### Existing Dependencies

The component also uses these existing packages:
- `react-markdown`: Core markdown rendering
- `rehype-raw`: HTML parsing support
- `react-syntax-highlighter`: Code block syntax highlighting
- `@mui/material`: Material-UI components and theming

### Theme Integration

The component is fully integrated with the Material-UI theme system:
- Uses `theme.palette.mode` for dark/light theme detection
- Uses `theme.palette.colors` for consistent color scheme
- Uses `theme.typography` for font families and sizes
- Uses `theme.spacing()` for consistent spacing
- Uses `theme.shape.borderRadius` for rounded corners

All styling matches the global theme styles defined in `frontend/src/theme.ts`.
