import "./globals.css";

export const metadata = {
  title: "AI Production OS",
  description: "Prompt to production software"
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
