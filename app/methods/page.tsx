import Link from "next/link"
import { MethodsDashboard } from "@/components/genomeai/methods-dashboard"

export const metadata = {
  title: "Model and Methods | GenomeAI",
  description: "Evaluation results and methods for the GenomeAI research prototype.",
}

export default function MethodsPage() {
  return (
    <main className="container mx-auto max-w-6xl space-y-6 px-4 py-8">
      <nav aria-label="Main navigation">
        <Link className="text-sm font-medium underline underline-offset-4" href="/">
          Back to VCF analysis
        </Link>
      </nav>
      <header className="space-y-2">
        <h1 className="text-3xl font-bold">Model and Methods</h1>
        <p className="max-w-3xl text-sm text-muted-foreground">
          This page reads the saved local evaluation report. It does not generate or estimate performance metrics.
        </p>
        <p className="font-semibold">
          Research and education prototype, not for clinical use.
        </p>
      </header>
      <MethodsDashboard />
    </main>
  )
}
