This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Firebase Hybrid Code Analyzer

The `/analyze` page offers two independent engines: **DevActive Backend**
and **Firebase Hybrid** (Firebase AI Logic, `GoogleAIBackend`,
`InferenceMode.PREFER_ON_DEVICE`). A Firebase failure never switches the
engine automatically, and the on-device / in-cloud label is shown only
when Firebase returns genuine `response.inferenceSource` metadata.

Required setup (see `.env.example` for the variable list):

1. Firebase console → **AI Services → AI Logic → Get started**. Choose the
   **Gemini Developer API** provider (no billing, Spark-compatible). Do
   **not** choose the Agent Platform / Vertex AI provider — it requires a
   billable Cloud project.
2. Firebase console → **Security → App Check → APIs tab**. The
   **Firebase AI Logic** row must be **Enforced** (it is enforced
   automatically by the guided setup). App Check enforcement is required
   for AI Logic as of 2026-11-02.
3. Firebase console → **Security → App Check → Apps tab** → register the
   web app and create a **reCAPTCHA v3** site key. Put that public key in
   `NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY`. App Check stays fail-closed:
   without the key no cloud request is sent.
4. Copy the web app configuration from **Project settings → General → Your
   apps** into the `NEXT_PUBLIC_FIREBASE_*` variables of `.env.local`.
5. For local development, set `NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG=true`,
   copy the debug token printed in the browser console and register it
   under **App Check → Apps → Manage debug tokens**. Never ship the debug
   provider in a production build.

Cloud-hosted fallback model: `gemini-3.5-flash-lite` by default
(Firebase documents it as "billing not required"). Override with
`NEXT_PUBLIC_FIREBASE_CLOUD_MODEL` using a Gemini Developer API model
that does not require the pay-as-you-go Blaze plan.

On-device inference requires desktop Chrome 139+ with the Prompt API and
the on-device model available; otherwise Firebase serves the request from
the cloud and reports `IN_CLOUD`. Automated tests use mocked Firebase
dependencies and never prove genuine on-device execution.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
