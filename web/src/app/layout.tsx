import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

const geistSans = localFont({
  src: "./fonts/GeistVF.woff",
  variable: "--font-geist-sans",
  weight: "100 900",
});
const geistMono = localFont({
  src: "./fonts/GeistMonoVF.woff",
  variable: "--font-geist-mono",
  weight: "100 900",
});

export const metadata: Metadata = {
  metadataBase: new URL("https://orvima.in"),
  title: "Orvima — Fail-Closed Browser Runtime & MCP Firewall",
  description:
    "Give Claude, Cursor, and Copilot eyes and hands on your real Chrome — behind a fail-closed Sentinel gate, Wispr-style ambient HUD, hash-chained traces, and deterministic Errands.",
  manifest: "/manifest.webmanifest",
  icons: {
    icon: "/icon.svg",
    apple: "/icon.svg",
  },
  openGraph: {
    title: "Orvima — Fail-Closed Browser Runtime & MCP Firewall",
    description:
      "Local-first browser automation MCP, universal MCP safety proxy, live viewport + phone approval queue, and tamper-evident flight recorder.",
    url: "https://orvima.in",
    images: ["/og.png"],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark scroll-smooth">
      <body className={`${geistSans.variable} ${geistMono.variable} bg-[#07090d] font-sans text-[#eef2f7] antialiased`}>
        {children}
      </body>
    </html>
  );
}
