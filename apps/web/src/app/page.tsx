import type { Metadata } from "next";

import { FrontPage } from "@/components/FrontPage";

export const metadata: Metadata = {
  title: { absolute: "Workflux Marketing HQ · Your AI marketing team" },
  description:
    "Twelve AI marketing employees who plan, write, design and track your marketing. You approve everything before it goes out.",
};

// Runs before the page shows: people who were signed in last time skip the front page,
// so they never see it flash before the app opens.
const SIGNED_IN_CHECK = `try{if(localStorage.getItem("wmhq_signed_in")==="1")document.documentElement.classList.add("wmhq-in")}catch(e){}`;

export default function Home() {
  return (
    <>
      <script dangerouslySetInnerHTML={{ __html: SIGNED_IN_CHECK }} />
      <FrontPage />
    </>
  );
}
