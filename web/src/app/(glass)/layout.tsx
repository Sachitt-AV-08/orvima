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

/** Puts the right look on before anything is painted, so the page never shows the wrong one first.
 *  "clock" is the look that follows the time; dark from about 5:30 in the evening to 6:30 in the morning. */
const LOOK = `try{var l=localStorage.getItem("orvima-look");var h=new Date();h=h.getHours()+h.getMinutes()/60;if(l==="eve"||(l==="clock"?h<6.394||h>17.606:l!=="day"&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("eve");var m=localStorage.getItem("orvima-move");if(m==="off"||(m!=="on"&&matchMedia("(prefers-reduced-motion: reduce)").matches))document.documentElement.classList.add("still")}catch(e){}`;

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
