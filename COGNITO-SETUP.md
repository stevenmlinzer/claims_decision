# Cognito sign-in for development

This setup uses the Cognito hosted login for the existing pool. The app binds to 127.0.0.1 on EC2; use an SSH tunnel and browse http://127.0.0.1:8000/claims. All application routes, API docs and first-decision endpoints require a valid signed-in session. The authorization-code flow uses PKCE, state, nonce, and Authlib ID token validation. Only a verified-email Cognito account can sign in; self-registration is disabled in the pool template. The issuer, client ID, domain and a generated session secret are configured in the ignored `.env` file. No Cognito secret is stored in source control.

## Complete setup

1. In the AWS Cognito console, open your pool, choose the `claimdesk-localhost-web` app client, and reveal or generate its client secret. Put it in the existing EC2 `.env` as `COGNITO_CLIENT_SECRET`. Do not paste it into chat or commit it to Git. Limit file permissions to the owning user.
2. Add your reviewer as a Cognito user if one does not exist, and ensure that Cognito marks its email as verified. Complete the invitation, temporary password change, and any MFA enrollment yourself.
3. From the EC2 project directory, run `sudo docker compose up -d --build` and check `sudo docker compose ps`. The app fails closed if the Cognito secret or other required configuration is missing; do not remove the database volume.
4. On your computer, run `ssh -i /Users/toni/.ssh/first-key-pair.pem -N -L 8000:127.0.0.1:8000 ubuntu@54.197.4.96`. Leave the terminal open. Visit http://127.0.0.1:8000/claims and sign in with Cognito.

This is a localhost-only development configuration. The HTTP session cookie is signed, HttpOnly and SameSite=Lax, and expires within 30 minutes, but is not encrypted; do not store tokens or sensitive information in it. Logout clears the browser cookie and Cognito hosted-login session, but a copied session cookie remains valid until expiration. A public deployment requires HTTPS, secure cookies, appropriate identity and authorization controls, network restrictions, and session revocation. The first-decision feature stays disabled unless explicitly configured separately. These tests use synthetic accounts and a simulated identity provider; a real sign-in has not been tested until the client secret and reviewer account are configured.
