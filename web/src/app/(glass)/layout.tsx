import type { Metadata, Viewport } from "next";

export const metadata: Metadata = {
  metadataBase: new URL("https://orvima.in"),
  title: "Orvima Chat",
  description:
    "Type it or say it. Orvima Chat answers, writes, builds small pages and, with Orvima on your computer, does the job for you. It asks before it sends, pays or deletes.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg", apple: "/icon-192.png" },
  alternates: { canonical: "/chat/" },
  openGraph: { title: "Orvima Chat", description: "Type it or say it. It asks before it sends, pays or deletes.", url: "https://orvima.in/chat/", images: ["/og.png"] },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  interactiveWidget: "resizes-content",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#cdebea" },
    { media: "(prefers-color-scheme: dark)", color: "#0c2f37" },
  ],
};

/** Puts the day or evening look on before anything is painted, so the page never shows the wrong one first. */
const LOOK = `try{var l=localStorage.getItem("orvima-look");if(l==="eve"||(l!=="day"&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("eve")}catch(e){}`;

export default function GlassLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: LOOK }} />
        <link rel="preload" href="/glass/fonts/geologica-300-700-latin.woff2" as="font" type="font/woff2" crossOrigin="" />
        {/* eslint-disable-next-line @next/next/no-css-tags */}
        <link rel="stylesheet" href="/glass/fonts.css" />
      </head>
      <body>{children}</body>
    </html>
  );
}
