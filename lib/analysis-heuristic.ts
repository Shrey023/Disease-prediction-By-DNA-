import type { AnalysisSuccess, AnalysisVariant } from "@/lib/analysis-response"

const demoVariants = [
  {
    gene: "BRCA1",
    position: 43124096,
    chromosome: "17",
    ref: "G",
    alt: "A",
    disease: "Hereditary Breast Cancer",
    score: 0.95,
  },
  {
    gene: "BRCA2",
    position: 32315086,
    chromosome: "13",
    ref: "C",
    alt: "T",
    disease: "Hereditary Breast Cancer",
    score: 0.92,
  },
  {
    gene: "TP53",
    position: 7577121,
    chromosome: "17",
    ref: "G",
    alt: "A",
    disease: "Li-Fraumeni Syndrome",
    score: 0.98,
  },
  {
    gene: "CFTR",
    position: 117199646,
    chromosome: "7",
    ref: "C",
    alt: "T",
    disease: "Cystic Fibrosis",
    score: 0.89,
  },
  {
    gene: "HTT",
    position: 3076604,
    chromosome: "4",
    ref: "CAG",
    alt: "CAG_repeat",
    disease: "Huntington's Disease",
    score: 0.94,
  },
  {
    gene: "FBN1",
    position: 48412340,
    chromosome: "15",
    ref: "G",
    alt: "A",
    disease: "Marfan Syndrome",
    score: 0.87,
  },
  {
    gene: "APOE",
    position: 44908822,
    chromosome: "19",
    ref: "C",
    alt: "T",
    disease: "Alzheimer's Disease",
    score: 0.76,
  },
  {
    gene: "MYBPC3",
    position: 47352960,
    chromosome: "11",
    ref: "G",
    alt: "A",
    disease: "Hypertrophic Cardiomyopathy",
    score: 0.94,
  },
  {
    gene: "MYH7",
    position: 23412755,
    chromosome: "14",
    ref: "C",
    alt: "T",
    disease: "Hypertrophic Cardiomyopathy",
    score: 0.93,
  },
]

export function heuristicFallbackAnalysis(content: string): AnalysisSuccess {
  const normalizedContent = content.toUpperCase()
  const lines = normalizedContent.split(/\r?\n/).filter((line) => line.trim() && !line.startsWith("#"))
  const contentHash = normalizedContent.split("").reduce((hash, character) => {
    return ((hash << 5) - hash + character.charCodeAt(0)) & 0xffffffff
  }, 0)
  const contentFactor = (Math.abs(contentHash % 1000) / 1000) * 0.2

  const variants: AnalysisVariant[] = []

  for (const variant of demoVariants) {
    const geneFound = normalizedContent.includes(variant.gene)
    const positionFound = normalizedContent.includes(String(variant.position))
    const refFound = normalizedContent.includes(variant.ref)
    const altFound = normalizedContent.includes(variant.alt)
    const detectionScore =
      (geneFound ? 0.4 : 0) +
      (positionFound ? 0.3 : 0) +
      (refFound ? 0.15 : 0) +
      (altFound ? 0.15 : 0) +
      contentFactor

    if (detectionScore <= 0.5) {
      continue
    }

    const contentQuality = Math.min(1, lines.length / 100)
    const pathogenicityScore = Math.min(0.99, variant.score * (0.8 + contentQuality * 0.2))
    const confidence = Math.max(0.75, Math.min(0.99, detectionScore + variant.score * 0.1))

    variants.push({
      id: String(variants.length + 1),
      variant: `${variant.gene} ${variant.ref}>${variant.alt}`,
      chromosome: variant.chromosome,
      position: variant.position,
      gene: variant.gene,
      pathogenicity_score: pathogenicityScore,
      disease: variant.disease,
      confidence,
      risk_level: pathogenicityScore > 0.8 ? "high" : pathogenicityScore > 0.6 ? "medium" : "low",
      description:
        "A text pattern matched an entry in the prototype demo list; this is not a validated genomic annotation.",
      recommendations: ["This research and education prototype does not provide medical advice."],
      is_known_pathogenic: false,
    })
  }

  return {
    analysis_mode: "heuristic_fallback",
    pathogenic_variants: variants,
    total_variants_analyzed: lines.length,
    analysis_summary:
      "Heuristic demo mode uses text-pattern matching only. It does not establish a variant or condition.",
  }
}
