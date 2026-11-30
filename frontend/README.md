# DevActive Frontend

The frontend application for **DevActive**, an AI-powered software engineering platform designed to help developers understand, analyze, and improve their code.

DevActive combines AI-powered code analysis with persistent analysis history and a hybrid inference experience powered by Firebase AI Logic.

The frontend is built with Next.js, React, TypeScript, and Tailwind CSS.

## Overview

The DevActive frontend provides the user interface for interacting with the platform's engineering tools and services.

Its Analyzer includes two independent execution engines:

1. **DevActive Backend** – uses the DevActive backend API and its configured AI providers.
2. **Firebase Hybrid** – uses Firebase AI Logic with Google's Gemini Developer API and the `PREFER_ON_DEVICE` inference mode.

These engines are independent. A Firebase failure does not silently switch the request to the DevActive backend engine.

The application reports the inference source only when genuine Firebase response metadata is available.

## Key Features

### Firebase Hybrid Code Analyzer

The Firebase Hybrid Analyzer uses Firebase AI Logic to provide AI-powered code analysis.

Its capabilities include:

- Code analysis and explanation.
- Bug detection and identification of potential problems.
- Suggested corrections and improvements.
- Follow-up assistance.
- Hybrid inference using Firebase AI Logic.
- Inference-source reporting when supported by the actual response metadata.

The Firebase configuration uses:

- Firebase AI Logic.
- Google Gemini Developer API.
- `GoogleAIBackend`.
- `InferenceMode.PREFER_ON_DEVICE`.

`PREFER_ON_DEVICE` expresses a preference for on-device execution. It does not guarantee that every request runs locally.

When on-device execution is unavailable, Firebase may process the request in the cloud. The application must report the actual inference source rather than assume that a request ran on-device.

### DevActive Backend Analyzer

The DevActive Backend Analyzer communicates with the existing DevActive backend API.

It is a separate execution path from Firebase Hybrid and uses the backend's configured AI provider.

### Persistent Analyzer History

Authenticated users can save and retrieve previous Analyzer sessions.

Analysis history is persisted through the DevActive backend and PostgreSQL database, allowing users to revisit previous work instead of losing it when they refresh the browser.

### Chrome Extension

DevActive also includes a Chrome Extension implementation focused on making code analysis accessible from the browser.

The extension is based on Chrome Manifest V3 and is intended to use the existing DevActive authentication and Analyzer services.

The implementation is undergoing final integration and interaction testing. It should not yet be considered a publicly released Chrome Web Store extension.

## Technology Stack

| Technology | Purpose |
|---|---|
| Next.js | Frontend application framework |
| React | User interface |
| TypeScript | Type-safe development |
| Tailwind CSS | Styling |
| Firebase AI Logic | Hybrid AI inference |
| Firebase App Check | Application verification and protection |
| reCAPTCHA Enterprise | App Check web provider |
| FastAPI | DevActive backend API |
| PostgreSQL | Persistent application and Analyzer data |
| Cloudflare Workers | Frontend hosting and deployment |

## Getting Started

### Prerequisites

Install the following:

- Node.js (use a version compatible with the project's package configuration).
- npm.
- Git.
- Access to the DevActive backend for authenticated and backend-powered features.
- A Firebase project configured for Firebase AI Logic.

### Installation

Clone the repository and enter the frontend directory:

```bash
git clone <YOUR_REPOSITORY_URL>
cd devactive/frontend
```

Install dependencies:

```bash
npm install
```

### Environment Configuration

Create a local environment file:

```bash
cp .env.example .env.local
```

Configure the variables required by the frontend.

Firebase web configuration uses the `NEXT_PUBLIC_FIREBASE_*` variables.

The Firebase App Check site key is supplied through:

```env
NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY=
```

The optional local-development debug setting is:

```env
NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG=true
```

The backend API URL must point to the intended DevActive backend environment. The production frontend currently communicates with:

```env
NEXT_PUBLIC_API_URL=https://devactive-api.onrender.com
```

Use the actual `.env.example` file as the authoritative list of required environment variables. Do not commit `.env.local`, private credentials, API keys, or other secrets.

## Firebase AI Logic Configuration

The Firebase Hybrid Analyzer requires Firebase AI Logic to be configured in the Firebase project.

### 1. Enable Firebase AI Logic

In the Firebase console:

1. Open the DevActive Firebase project.
2. Navigate to **AI Services → AI Logic**.
3. Select **Get started**.
4. Choose the **Gemini Developer API** provider.

DevActive is configured to use the Gemini Developer API rather than the Vertex AI provider.

### 2. Configure Firebase App Check

Firebase App Check protects the Firebase AI Logic integration.

The web application uses:

- Firebase App Check.
- `ReCaptchaEnterpriseProvider`.
- A reCAPTCHA Enterprise site key.

In the Firebase console:

1. Open **Security → App Check**.
2. Register the web application if it has not already been registered.
3. Configure the reCAPTCHA Enterprise provider.
4. Configure enforcement for Firebase AI Logic according to the project's security requirements.

The frontend uses:

```env
NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY=
```

App Check is designed to fail closed when the required configuration is unavailable. Do not bypass App Check or silently send Firebase AI Logic requests without the required protection.

### 3. Local Development Debugging

For local development, Firebase App Check debug mode may be enabled using:

```env
NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG=true
```

Register the generated debug token in the Firebase console under App Check debug tokens.

Debug configuration and tokens must not be included in production builds or committed to the repository.

### 4. Hybrid Inference Behavior

The Firebase Hybrid Analyzer uses:

```text
GoogleAIBackend
InferenceMode.PREFER_ON_DEVICE
```

On-device inference depends on browser compatibility, device capabilities, and model availability.

If on-device inference is unavailable, Firebase may process the request in the cloud.

The application distinguishes between:

- `ON_DEVICE`
- `IN_CLOUD`
- `UNCONFIRMED`

These values must reflect actual inference metadata. Automated tests using mocked Firebase dependencies validate application behavior but do not establish that genuine on-device inference occurred.

## Running the Application

Start the development server:

```bash
npm run dev
```

Open:

```text
http://localhost:3000
```

The application uses the Next.js development server and automatically reloads changes during development.

## Testing

Run the tests configured in the project.

For Firebase-specific tests:

```bash
npm run test:firebase
```

For other test commands, consult the available scripts in `package.json`.

Tests should be run before committing frontend changes.

## Production Deployment

DevActive's frontend is deployed using **Cloudflare Workers with the OpenNext Cloudflare adapter**.

The production frontend is available at:

https://devactive.ayandipe4john.workers.dev

The production backend is hosted separately on Render:

https://devactive-api.onrender.com

### Deployment responsibilities

| Service | Responsibility |
|---|---|
| Cloudflare Workers | Hosts the Next.js frontend |
| Render Web Service | Hosts the FastAPI backend |
| Render PostgreSQL | Stores persistent application data |
| Resend | Handles transactional email delivery |
| Firebase | Provides Firebase AI Logic and App Check services |

Frontend deployment and backend deployment are separate operations.

Before deploying, verify the current Cloudflare configuration, production environment variables, and available deployment scripts in `package.json`.

Do not use the default Vercel deployment instructions for this project.

## Related Infrastructure

- **Frontend:** https://devactive.ayandipe4john.workers.dev
- **Backend API:** https://devactive-api.onrender.com
- **Backend health check:** https://devactive-api.onrender.com/health
- **Cloudflare dashboard:** https://dash.cloudflare.com/
- **Render dashboard:** https://dashboard.render.com/
- **Resend dashboard:** https://resend.com/

Production credentials and secret environment variables must remain in their respective hosting platforms and must never be committed to Git.

## Project Structure

The frontend contains the Next.js application, shared components, Firebase integration, API communication, and Chrome Extension implementation.

Relevant areas include:

```text
frontend/
├── app/
├── components/
├── lib/
├── extension/
├── public/
├── package.json
├── .env.example
└── README.md
```

The actual directory structure may contain additional application modules and configuration files.

## Development Guidelines

- Preserve the separation between DevActive Backend and Firebase Hybrid execution.
- Do not introduce silent provider fallback.
- Preserve Firebase AI Logic inference-source reporting.
- Keep Firebase App Check enabled and correctly configured.
- Never expose private environment variables or credentials.
- Maintain authenticated ownership of persistent Analyzer sessions.
- Run relevant tests before committing changes.
- Keep frontend and backend deployment responsibilities separate.

## About DevActive

DevActive is being developed as a broader AI-powered software engineering platform.

The Firebase Hybrid Code Analyzer is one important part of that vision: bringing hybrid AI inference and accessible code analysis into a persistent developer workflow.

The longer-term direction includes deeper project understanding, autonomous investigation, controlled code repair, independent verification, and reusable engineering knowledge.

These broader capabilities are being developed separately from the Firebase Hybrid Analyzer.
