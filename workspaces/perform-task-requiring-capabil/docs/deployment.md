# Deployment Strategy: Perform Task Requiring Capabil

## Target Environments
- **Local Development**: Node.js runtime inside isolated workspace
- **Preview / Staging**: Cloudflare Pages preview via Wrangler
- **Production**: Separately gated behind policy approval

## Wrangler Deployment Flow
```bash
npm run build
npx wrangler pages deploy dist --project-name perform-task-requiring-capabil --branch preview
```

## Verification Gates
1. HTTP 200 on preview URL
2. Valid Content-Type and static asset delivery
3. Security headers verified (CSP, X-Content-Type-Options)
