# Architecture Specification: ExpenseFlow

## Mission & Overview
Smart multi-category expense, budget, and cash flow tracker.

## Technology Stack
- **Framework**: Astro
- **Styling**: Tailwind CSS
- **Language**: TypeScript (Strict Mode)
- **Runtime**: Node.js
- **Deployment**: Cloudflare Pages / Wrangler

## Component Hierarchy & Organization
- `src/components/`: Reusable, accessible UI components with strict props
- `src/layouts/`: Common page wrappers (semantic HTML5, meta tags, responsive nav)
- `src/pages/`: File-based routes generating static or server-rendered output
- `src/styles/`: Global styles and Tailwind directives
- `src/lib/`: Type definitions, validation schemas, and storage abstractions

## Security & Isolation Constraints
- Strict Content-Security-Policy (CSP) headers
- Zero hardcoded API keys or external credentials
- Cloudflare preview deployment executed only with validated tokens via CredentialBroker
