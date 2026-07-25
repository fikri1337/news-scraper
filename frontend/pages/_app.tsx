import type { AppProps } from "next/app";
import { Toaster } from "react-hot-toast";
import "../styles/globals.css";

export default function App({ Component, pageProps }: AppProps) {
  return (
    <>
      <Toaster position="top-center" toastOptions={{ duration: 5000 }} />
      <Component {...pageProps} />
    </>
  );
}
