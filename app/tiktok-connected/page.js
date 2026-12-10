// Landing page for the one-time TikTok connection (scripts/connect-social.py tiktok).
// TikTok only redirects to HTTPS addresses, so the sign-in code arrives here and the
// owner copies the address back into the terminal. Nothing is stored or sent anywhere.
export const metadata = {
  title: 'TikTok connection - McqsBase',
  robots: { index: false, follow: false },
};

export default function TikTokConnectedPage() {
  return (
    <main style={{ maxWidth: 560, margin: '64px auto', padding: 24, fontFamily: 'system-ui, sans-serif', lineHeight: 1.5 }}>
      <h1 style={{ fontSize: 24, marginBottom: 12 }}>TikTok sign-in finished</h1>
      <p>Copy the full address from your browser&apos;s address bar and paste it into the terminal window that asked for it.</p>
      <p style={{ color: '#666', fontSize: 14 }}>You can close this tab afterwards.</p>
    </main>
  );
}
