import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AuthProvider } from "react-oidc-context";
import App from "./App.jsx";
import "./App.css";

// Cognito settings, baked in at build time from Terraform outputs.
// Deploy: scripts/deploy_frontend.ps1 sets them. Local dev: scripts/write_frontend_env.ps1
// writes them to frontend/.env.local.
const authority = import.meta.env.VITE_COGNITO_AUTHORITY;
const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID;

const oidcConfig = {
  authority,
  client_id: clientId,
  redirect_uri: window.location.origin,
  response_type: "code", // authorization code + PKCE
  scope: "openid email profile",
  // After coming back from the login page, remove ?code=...&state=... from the address bar.
  onSigninCallback: () => window.history.replaceState({}, document.title, window.location.pathname),
};

const root = createRoot(document.getElementById("root"));

if (!authority || !clientId) {
  root.render(
    <div className="center-screen">
      <h1>LogSenseAI</h1>
      <p className="error">
        Login is not configured. Run <code>.\scripts\write_frontend_env.ps1</code>, then restart{" "}
        <code>npm run dev</code>.
      </p>
    </div>,
  );
} else {
  root.render(
    <StrictMode>
      <AuthProvider {...oidcConfig}>
        <App />
      </AuthProvider>
    </StrictMode>,
  );
}
