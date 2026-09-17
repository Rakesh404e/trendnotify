# Architecture Specification: TaskBoard

## Mission & Overview
Build a small production-style web application called TaskBoard where users can create, view, filter and complete tasks. Research current Astro, Tailwind CSS and TypeScript practices first. Create a production-style architecture and file structure before implementation. Identify and acquire permitted skills where necessary. Implement the application in an isolated workspace. Run QA and security checks. Deploy the validated preview build to Cloudflare using Wrangler so the operator can inspect it. Do not modify existing production infrastructure, DNS, IAM, or unrelated Cloudflare resources. Verify the deployed application and continue autonomously within existing TrendNotify policies.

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
