import type { Metadata } from "next";
import { Inter, JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-jakarta",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-jetbrains",
  display: "swap",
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
    <html lang="en" className={`${inter.variable} ${jakarta.variable} ${jetbrainsMono.variable} dark scroll-smooth`}>
      <body className="bg-[#07090d] font-sans text-[#eef2f7] antialiased">
        {children}
      </body>
    </html>
  );
}
