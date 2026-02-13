# Frontend Architecture

## Technology Stack

| Technology | Version | Purpose |
|-----------|---------|---------|
| React | 19.2.0 | UI component library |
| Vite | 7.3.1 | Build tool + dev server |
| Custom CSS | - | Styling (no framework dependency) |
| Google Fonts | - | Space Grotesk + Space Mono typography |

## Design System: Cyberpunk Industrial Theme

### Visual Language
The UI follows a **cyberpunk/industrial control panel** aesthetic:
- **Dark background** (`#050505`) with subtle grid overlay
- **Neon green accent** (`#00ff9d`) for active elements
- **Monospace typography** for data and system-like feel
- **Scanline overlay** for CRT monitor effect
- **Corner bracket decorations** on panels

### Color Palette
```
--bg-color:       #050505   (near-black background)
--panel-bg:       #0f0f0f   (slightly lighter panels)
--border-color:   #333      (subtle borders)
--accent-color:   #00ff9d   (cyberpunk green - primary action)
--error-color:    #ff3366   (red - errors and delete)
--warning-color:  #ffcc00   (yellow - provisioning state)
--text-primary:   #e0e0e0   (light gray text)
--text-secondary: #888      (muted text)
```

### Typography
- **Space Grotesk** (sans-serif) - Headings and display text
- **Space Mono** (monospace) - Data, labels, code-like elements

## Component Structure

```
App.jsx (Single Page Application)
|
+-- Header
|   +-- Title + system status
|   +-- Stats bar (instance count, ready count)
|   +-- Timestamp
|
+-- Create Store Panel
|   +-- Input form (name field + deploy button)
|   +-- Error display (dismissable on click)
|
+-- Store Grid (auto-fill responsive grid)
|   +-- Store Card (per store)
|       +-- Card Header (name, id, namespace, status badge)
|       +-- Card Body (type, created, provisioned, URLs)
|       +-- Error inline (if failed)
|       +-- Card Actions (retry btn if failed, delete btn)
|
+-- Audit Log Section (collapsible)
    +-- Toggle button
    +-- Log entries (color-coded: green/red/gray)
```

## State Management

### State Variables
| State | Type | Purpose |
|-------|------|---------|
| `stores` | Array<Store> | List of all stores from API |
| `newStoreName` | String | Input field value |
| `loading` | Boolean | Form submission loading state |
| `error` | String|null | Error message to display |
| `lastUpdate` | Date | Timestamp of last successful fetch |
| `auditLog` | Array<AuditEntry> | Recent audit log entries |
| `showAudit` | Boolean | Audit log visibility toggle |

### Data Flow
```
User Action -> State Update -> API Call -> State Update -> Re-render
                                  ^
                                  |
                          setInterval(3s) polling
```

## API Communication

### Endpoints Used
| Method | Endpoint | Purpose |
|--------|---------|---------|
| GET | `/api/stores` | Fetch all stores (polled every 3s) |
| POST | `/api/stores` | Create new store |
| DELETE | `/api/stores/{id}` | Delete store |
| POST | `/api/stores/{id}/retry` | Retry failed provisioning |
| GET | `/api/audit-log?limit=20` | Fetch audit log (polled every 5s when visible) |

### Error Handling
- API errors are parsed from JSON response (`detail` field)
- Network errors show generic message
- Errors are dismissable by clicking
- Transient polling errors are logged to console (not shown to user)

## CSS Architecture

### Methodology: Component-Scoped CSS
- No CSS modules or CSS-in-JS (keeps it simple)
- BEM-like naming: `.store-card`, `.card-header`, `.card-actions`
- CSS custom properties for theming
- Single `App.css` file (< 320 lines)

### Responsive Design
- CSS Grid with `auto-fill, minmax(350px, 1fr)` for store cards
- Flexbox for internal card layout
- Max-width container (1400px) with auto margins

### Animations
- **Loader bar**: CSS-only indeterminate progress animation
- **Pulse border**: Animated border for "Provisioning" state
- **Hover lift**: `translateY(-4px)` on store cards
- **Button glow**: Box-shadow on hover with accent color

## Key UX Decisions

1. **Real-time polling** (3s): Fast enough to feel live, light enough not to overload
2. **Optimistic delete**: Immediately shows "Deleting" before server confirms
3. **Auto-uppercase input**: Store names are always uppercase (industrial feel)
4. **Status badges with data attributes**: CSS-only status coloring via `[data-status]`
5. **Retry button only on Failed**: Clean UI - no retry button cluttering Ready stores
6. **Audit log hidden by default**: Power user feature, keeps UI clean
7. **Error auto-dismiss on click**: Reduces stale error messages

## Build & Deployment

### Development
```bash
cd frontend
npm install
npm run dev    # Starts Vite dev server with API proxy to localhost:8000
```

### Production Build
```dockerfile
# Stage 1: Build
FROM node:18-alpine as build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build

# Stage 2: Serve
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
```

### Vite Proxy Configuration
```javascript
// vite.config.js
server: {
  proxy: {
    '/api': {
      target: 'http://localhost:8000',
      changeOrigin: true,
      rewrite: (path) => path.replace(/^\/api/, ''),
    },
  },
}
```

This allows `fetch('/api/stores')` to work in both:
- **Dev mode**: Vite proxies to `localhost:8000/stores`
- **Production**: NGINX Ingress rewrites `/api/stores` to backend `/stores`
