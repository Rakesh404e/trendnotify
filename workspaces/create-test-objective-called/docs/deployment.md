# Deployment Strategy: Create Test Objective Called

## Target Environments
- **Local Development**: Node.js runtime inside isolated workspace
- **Preview / Staging**: Cloudflare Pages preview via Wrangler
- **Production**: Separately gated behind policy approval

## Wrangler Deployment Flow
```bash
npm run build
npx wrangler pages deploy dist --project-name create-test-objective-called --branch preview
```

## Verification Gates
1. HTTP 200 on preview URL
2. Valid Content-Type and static asset delivery
3. Security headers verified (CSP, X-Content-Type-Options)
