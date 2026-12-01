"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import type { AnnotationVariant } from "@/lib/analysis-response"

type SortColumn = "chromosome" | "position" | "match_status"
type FilterValue = "all" | "matched" | "not_in_local_annotation_set"

const chromosomeOrder = (chromosome: string) => {
  const value = chromosome.replace(/^chr/i, "")
  const number = Number(value)
  return Number.isNaN(number) ? 100 : number
}

export function VariantTable({
  variants,
  onSelect,
}: {
  variants: AnnotationVariant[]
  onSelect: (variant: AnnotationVariant) => void
}) {
  const [sortColumn, setSortColumn] = useState<SortColumn>("chromosome")
  const [sortDirection, setSortDirection] = useState<"ascending" | "descending">("ascending")
  const [filter, setFilter] = useState<FilterValue>("all")

  const visibleVariants = useMemo(() => {
    return variants
      .filter((variant) => filter === "all" || variant.match_status === filter)
      .slice()
      .sort((left, right) => {
        let comparison = 0
        if (sortColumn === "chromosome") {
          comparison = chromosomeOrder(left.chromosome) - chromosomeOrder(right.chromosome)
        } else if (sortColumn === "position") {
          comparison = left.position - right.position
        } else {
          comparison = left.match_status.localeCompare(right.match_status)
        }
        return sortDirection === "ascending" ? comparison : -comparison
      })
  }, [filter, sortColumn, sortDirection, variants])

  function changeSort(column: SortColumn) {
    if (column === sortColumn) {
      setSortDirection((direction) => direction === "ascending" ? "descending" : "ascending")
      return
    }
    setSortColumn(column)
    setSortDirection("ascending")
  }

  function sortButton(column: SortColumn, label: string) {
    return (
      <th aria-sort={sortColumn === column ? sortDirection : "none"} scope="col">
        <Button
          aria-label={`Sort by ${label}`}
          className="h-auto px-1 py-1 font-semibold"
          onClick={() => changeSort(column)}
          variant="ghost"
        >
          {label}
          {sortColumn === column ? (sortDirection === "ascending" ? " ↑" : " ↓") : ""}
        </Button>
      </th>
    )
  }

  return (
    <section aria-labelledby="variant-table-title" className="space-y-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold" id="variant-table-title">Variant results</h2>
          <p className="text-sm text-muted-foreground">
            Select a row to inspect its evidence. Unmatched variants are not classified as benign.
          </p>
        </div>
        <div className="space-y-1">
          <label className="block text-sm font-medium" htmlFor="match-filter">Filter by match status</label>
          <select
            className="min-h-10 rounded-md border border-input bg-background px-3 text-sm"
            id="match-filter"
            onChange={(event) => setFilter(event.target.value as FilterValue)}
            value={filter}
          >
            <option value="all">All variants</option>
            <option value="matched">Matched local evidence</option>
            <option value="not_in_local_annotation_set">Not in local annotation set</option>
          </select>
        </div>
      </div>
      {visibleVariants.length === 0 ? (
        <p className="rounded-md border p-6 text-center text-muted-foreground">
          {variants.length === 0
            ? "No variant records were found in this VCF."
            : "No variants match the selected filter."}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full min-w-[42rem] border-collapse text-left text-sm">
            <caption className="sr-only">Parsed VCF variant records and local annotation match status</caption>
            <thead className="bg-muted/60">
              <tr>
                {sortButton("chromosome", "Chromosome")}
                {sortButton("position", "Position")}
                <th scope="col">REF &gt; ALT</th>
                {sortButton("match_status", "Match status")}
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {visibleVariants.map((variant) => (
                <tr className="border-t" key={variant.variant_id}>
                  <td className="px-3 py-3 font-mono">chr{variant.chromosome}</td>
                  <td className="px-3 py-3 font-mono">{variant.position.toLocaleString()}</td>
                  <td className="px-3 py-3 font-mono">{variant.ref} &gt; {variant.alt}</td>
                  <td className="px-3 py-3">
                    {variant.match_status === "matched"
                      ? "Matched local evidence"
                      : "Not in local annotation set"}
                  </td>
                  <td className="px-3 py-3">
                    <Button
                      aria-label={`View evidence for ${variant.variant_id}`}
                      onClick={() => onSelect(variant)}
                      size="sm"
                      variant="outline"
                    >
                      View evidence
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p aria-live="polite" className="border-t px-3 py-2 text-xs text-muted-foreground">
            Showing {visibleVariants.length} of {variants.length} variant records.
          </p>
        </div>
      )}
    </section>
  )
}
