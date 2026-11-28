# kiro

A voice assistant that keeps the books for a small Indian kirana shop. The shopkeeper just talks, in Hindi or
Hinglish, and kiro writes it down:

- "Kiro, 20 पैकेट पारले-जी आए" adds 20 to stock
- "2 पैकेट मैगी बेचे" records the sale and updates the stock
- "शर्मा जी को 2 अमूल बटर उधार दिए" records the sale on Sharma ji's udhaar (credit) account
- "कितना अमूल बटर बचा है?", "किस किस का उधार बाकी है?" answers from the records

kiro reads every entry back so mistakes get caught, warns about low stock, and has a dashboard showing stock,
today's sales and pending udhaar, updated live.

## Setup

You need [Docker](https://www.docker.com/products/docker-desktop/).

1. Get the code:
   ```
   git clone https://github.com/Kiro-voice/kiro.git
   cd kiro
   ```
2. Add your API keys:
   ```
   cp .env.example .env
   ```
   Then open `.env` and fill in `SARVAM_API_KEY` (needed for voice) and `GROQ_API_KEY` (optional).
3. Start it:
   ```
   docker compose up
   ```
4. Open http://localhost:8000. On the **Assistant** tab, click the mic and say "Kiro", or hold Space and talk.
   The **Dashboard** tab shows the shop's records.

Notes:
- The first start takes a few minutes: it installs everything and downloads the speech models. After that it starts quickly.
- After changing the code, run `docker compose up --build` to rebuild.
- Without keys, the page and dashboard still work; voice stays off and the page says which key is missing.
- The shop's data is kept between restarts. To start again from the demo data: `docker compose down -v`.
- The browser needs permission to use the mic, and an internet connection (the page loads its libraries online).
