"use client"

import type React from "react"
import jsPDF from "jspdf"

import { useState } from "react"
import { Upload, Dna as DNA, Brain, FileText, AlertTriangle, CheckCircle, Clock, Download } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Badge } from "@/components/ui/badge"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Alert, AlertDescription } from "@/components/ui/alert"

interface AnalysisResult {
  id: string
  variant: string
  chromosome: string
  position: number
  riskLevel: "high" | "medium" | "low"
  condition: string
  confidence: number
  description: string
  recommendations: string[]
}

export default function DNAAnalyzer() {
  const [file, setFile] = useState<File | null>(null)
  const [isAnalyzing, setIsAnalyzing] = useState(false)
  const [progress, setProgress] = useState(0)
  const [results, setResults] = useState<AnalysisResult[]>([])
  const [analysisComplete, setAnalysisComplete] = useState(false)

  const handleFileUpload = (event: React.ChangeEvent<HTMLInputElement>) => {
    const uploadedFile = event.target.files?.[0]
    if (uploadedFile) {
      setFile(uploadedFile)
      setResults([])
      setAnalysisComplete(false)
    }
  }

  const exportToPDF = () => {
    if (results.length === 0) return

    const doc = new jsPDF()

    // Set up PDF styling
    doc.setFontSize(20)
    doc.text("DNA Variant Analysis Report", 20, 30)

    doc.setFontSize(12)
    doc.text(`Generated: ${new Date().toLocaleDateString()}`, 20, 45)

    // Summary section
    doc.setFontSize(16)
    doc.text("SUMMARY", 20, 65)

    doc.setFontSize(11)
    const summaryText = [
      `Total variants analyzed: ${results.length}`,
      `High risk variants: ${results.filter((r) => r.riskLevel === "high").length}`,
      `Medium risk variants: ${results.filter((r) => r.riskLevel === "medium").length}`,
      `Low risk variants: ${results.filter((r) => r.riskLevel === "low").length}`,
    ]

    summaryText.forEach((text, index) => {
      doc.text(text, 20, 80 + index * 8)
    })

    // Detailed results section
    doc.setFontSize(16)
    doc.text("DETAILED RESULTS", 20, 120)

    let yPosition = 135

    results.forEach((result, index) => {
      // Check if we need a new page
      if (yPosition > 250) {
        doc.addPage()
        yPosition = 30
      }

      doc.setFontSize(14)
      doc.text(`${index + 1}. ${result.condition}`, 20, yPosition)
      yPosition += 10

      doc.setFontSize(10)
      doc.text(`Variant: ${result.variant}`, 25, yPosition)
      yPosition += 6
      doc.text(`Location: Chr${result.chromosome}:${result.position.toLocaleString()}`, 25, yPosition)
      yPosition += 6
      doc.text(`Risk Level: ${result.riskLevel.toUpperCase()}`, 25, yPosition)
      yPosition += 6
      doc.text(`Confidence: ${result.confidence}%`, 25, yPosition)
      yPosition += 10

      // Description with text wrapping
      const descriptionLines = doc.splitTextToSize(result.description, 160)
      doc.text("Description:", 25, yPosition)
      yPosition += 6
      doc.text(descriptionLines, 25, yPosition)
      yPosition += descriptionLines.length * 5 + 5

      // Recommendations
      doc.text("Recommendations:", 25, yPosition)
      yPosition += 6
      result.recommendations.forEach((rec) => {
        const recLines = doc.splitTextToSize(`• ${rec}`, 155)
        doc.text(recLines, 30, yPosition)
        yPosition += recLines.length * 5 + 2
      })

      yPosition += 10
    })

    // Add disclaimer on new page if needed
    if (yPosition > 220) {
      doc.addPage()
      yPosition = 30
    }

    doc.setFontSize(12)
    doc.text("IMPORTANT DISCLAIMER", 20, yPosition)
    yPosition += 10

    doc.setFontSize(10)
    const disclaimerText = doc.splitTextToSize(
      "These results are for research purposes only and should not be used for clinical decision-making without consultation with a qualified healthcare provider or genetic counselor.",
      160,
    )
    doc.text(disclaimerText, 20, yPosition)

    // Save the PDF
    doc.save(`DNA_Analysis_Report_${new Date().toISOString().split("T")[0]}.pdf`)
  }

  const analyzeWithML = async () => {
    if (!file) return

    setIsAnalyzing(true)
    setProgress(0)

    // Create form data
    const formData = new FormData()
    formData.append("file", file)

    // Show progress updates
    const progressInterval = setInterval(() => {
      setProgress((prev) => {
        if (prev >= 90) {
          clearInterval(progressInterval)
          return 90
        }
        return prev + 10
      })
    }, 1000)

    console.log("[v0] Sending file to ML analysis API...")

    try {
      // Call real ML analysis API
      const response = await fetch("/api/analyze", {
        method: "POST",
        body: formData,
      })

      clearInterval(progressInterval)
      setProgress(100)

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${response.statusText}`)
      }

      const result = await response.json()
      console.log("[v0] ML analysis result:", result)

      if (result.error) {
        throw new Error(result.error)
      }

      if (result.pathogenic_variants && result.pathogenic_variants.length > 0) {
        const convertedResults: AnalysisResult[] = result.pathogenic_variants.map((variant: any, index: number) => ({
          id: (index + 1).toString(),
          variant: `${variant.gene} variant`,
          chromosome: variant.chromosome?.toString() || "Unknown",
          position: variant.position || 0,
          riskLevel: (variant.pathogenicity_score > 0.8
            ? "high"
            : variant.pathogenicity_score > 0.6
              ? "medium"
              : "low") as "high" | "medium" | "low",
          condition: variant.disease || "Unknown condition",
          confidence: Math.round((variant.pathogenicity_score || 0) * 100),
          description: `Pathogenic variant in ${variant.gene} gene associated with ${variant.disease}.`,
          recommendations: [
            "Consult with a genetic counselor to discuss results",
            "Consider additional family screening if indicated",
            "Regular monitoring and preventive care as recommended",
            "Discuss treatment options with healthcare providers",
          ],
        }))

        setResults(convertedResults)
      } else {
        // No variants found - this is a valid result, not an error
        setResults([])
      }

      setAnalysisComplete(true)
      setFile(null)
      // Reset file input
      const fileInput = document.getElementById("file-upload") as HTMLInputElement
      if (fileInput) fileInput.value = ""
    } catch (error) {
      console.error("[v0] Analysis failed:", error)
      alert(`Analysis failed: ${error.message}`)
    } finally {
      setIsAnalyzing(false)
    }
  }

  const simulateAnalysis = async () => {
    if (!file) return

    setIsAnalyzing(true)
    setProgress(0)

    // Simulate ML analysis with progress updates
    const steps = [
      { progress: 20, message: "Preprocessing DNA sequences..." },
      { progress: 40, message: "Running variant calling algorithms..." },
      { progress: 60, message: "Applying machine learning models..." },
      { progress: 80, message: "Analyzing pathogenicity scores..." },
      { progress: 100, message: "Generating clinical interpretations..." },
    ]

    for (const step of steps) {
      await new Promise((resolve) => setTimeout(resolve, 1500))
      setProgress(step.progress)
    }

    // Simulate analysis results
    const mockResults: AnalysisResult[] = [
      {
        id: "1",
        variant: "BRCA1 c.5266dupC",
        chromosome: "17",
        position: 41197694,
        riskLevel: "high",
        condition: "Hereditary Breast and Ovarian Cancer",
        confidence: 94.2,
        description:
          "Pathogenic frameshift variant in BRCA1 gene associated with significantly increased risk of breast and ovarian cancer.",
        recommendations: [
          "Genetic counseling recommended",
          "Enhanced screening protocols",
          "Consider prophylactic measures",
          "Family cascade testing advised",
        ],
      },
      {
        id: "2",
        variant: "APOE ε4/ε4",
        chromosome: "19",
        position: 45411941,
        riskLevel: "medium",
        condition: "Alzheimer's Disease Risk",
        confidence: 87.6,
        description: "Homozygous APOE ε4 variant associated with increased risk of late-onset Alzheimer's disease.",
        recommendations: [
          "Lifestyle modifications for brain health",
          "Regular cognitive assessments",
          "Cardiovascular risk management",
          "Consider research participation",
        ],
      },
      {
        id: "3",
        variant: "CYP2D6*4/*4",
        chromosome: "22",
        position: 42126611,
        riskLevel: "medium",
        condition: "Drug Metabolism Variant",
        confidence: 91.8,
        description: "Poor metabolizer phenotype for CYP2D6-metabolized medications including many psychiatric drugs.",
        recommendations: [
          "Pharmacogenomic testing confirmation",
          "Medication dosing adjustments",
          "Alternative drug selection",
          "Inform healthcare providers",
        ],
      },
      {
        id: "4",
        variant: "HFE C282Y/H63D",
        chromosome: "6",
        position: 26093141,
        riskLevel: "low",
        condition: "Hereditary Hemochromatosis",
        confidence: 76.3,
        description: "Compound heterozygous variants with mild to moderate iron overload risk.",
        recommendations: [
          "Iron studies monitoring",
          "Dietary iron awareness",
          "Regular health check-ups",
          "Family screening consideration",
        ],
      },
    ]

    setResults(mockResults)
    setIsAnalyzing(false)
    setAnalysisComplete(true)
    setFile(null)
    // Reset file input
    const fileInput = document.getElementById("file-upload") as HTMLInputElement
    if (fileInput) fileInput.value = ""
  }

  const getRiskColor = (risk: string) => {
    switch (risk) {
      case "high":
        return "bg-destructive text-destructive-foreground"
      case "medium":
        return "bg-warning text-warning-foreground"
      case "low":
        return "bg-success text-success-foreground"
      default:
        return "bg-muted text-muted-foreground"
    }
  }

  const getRiskIcon = (risk: string) => {
    switch (risk) {
      case "high":
        return <AlertTriangle className="h-4 w-4" />
      case "medium":
        return <Clock className="h-4 w-4" />
      case "low":
        return <CheckCircle className="h-4 w-4" />
      default:
        return null
    }
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-background via-background to-muted/20">
      {/* Header */}
      <header className="border-b border-border/50 bg-card/80 backdrop-blur-xl sticky top-0 z-50 shadow-sm">
        <div className="container mx-auto px-4 py-6">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="absolute inset-0 bg-primary/20 blur-xl rounded-full"></div>
                <DNA className="h-8 w-8 text-primary relative z-10" />
              </div>
              <div>
                <h1 className="text-3xl font-bold bg-gradient-to-r from-foreground to-foreground/70 bg-clip-text text-transparent">
                  GenomeAI
                </h1>
              </div>
            </div>
            <Badge variant="secondary" className="ml-2 bg-primary/10 text-primary border-primary/20">
              Beta
            </Badge>
          </div>
          <p className="text-muted-foreground mt-3 text-balance text-sm md:text-base max-w-2xl">
            Advanced machine learning platform for detecting genetic variants and disease markers from DNA sequencing
            data
          </p>
        </div>
      </header>

      <main className="container mx-auto px-4 py-8 md:py-12">
        <div className="max-w-6xl mx-auto space-y-8 md:space-y-12">
          {/* Upload Section */}
          <Card className="border-2 shadow-xl shadow-primary/5 hover:shadow-2xl hover:shadow-primary/10 transition-all duration-300">
            <CardHeader className="pb-4">
              <CardTitle className="flex items-center gap-3 text-2xl">
                <div className="p-2 rounded-lg bg-primary/10">
                  <Upload className="h-5 w-5 text-primary" />
                </div>
                Upload DNA Sequencing Data
              </CardTitle>
              <CardDescription className="text-base mt-2">
                Upload your VCF, FASTQ, or other genomic data files for analysis. Supported formats: .vcf, .fastq,
                .fasta, .bam
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="space-y-6">
                <div className="group relative border-2 border-dashed border-border rounded-xl p-12 text-center hover:border-primary/50 hover:bg-primary/5 transition-all duration-300 cursor-pointer overflow-hidden">
                  <div className="absolute inset-0 bg-gradient-to-br from-primary/5 via-transparent to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300"></div>
                  <input
                    type="file"
                    id="file-upload"
                    className="hidden"
                    accept=".vcf,.fastq,.fasta,.bam,.gz"
                    onChange={handleFileUpload}
                  />
                  <label htmlFor="file-upload" className="cursor-pointer relative z-10 block">
                    <div className="mx-auto mb-6 w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center group-hover:bg-primary/20 group-hover:scale-110 transition-all duration-300">
                      <FileText className="h-8 w-8 text-primary" />
                    </div>
                    <p className="text-lg font-semibold mb-2 text-foreground group-hover:text-primary transition-colors">
                      {file ? file.name : "Choose a file or drag and drop"}
                    </p>
                    <p className="text-sm text-muted-foreground">Maximum file size: 10GB</p>
                  </label>
                </div>

                {file && (
                  <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-5 bg-gradient-to-r from-muted/50 to-muted/30 rounded-xl border border-border/50 shadow-sm animate-in slide-in-from-top-2 duration-300">
                    <div className="flex items-center gap-4 flex-1 min-w-0">
                      <div className="p-2 rounded-lg bg-primary/10 shrink-0">
                        <FileText className="h-5 w-5 text-primary" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="font-semibold truncate">{file.name}</p>
                        <p className="text-sm text-muted-foreground">{(file.size / 1024 / 1024).toFixed(2)} MB</p>
                      </div>
                    </div>
                    <Button 
                      onClick={analyzeWithML} 
                      disabled={isAnalyzing} 
                      className="flex items-center gap-2 bg-primary hover:bg-primary/90 shadow-lg shadow-primary/20 hover:shadow-xl hover:shadow-primary/30 transition-all duration-300 w-full sm:w-auto"
                      size="lg"
                    >
                      <Brain className="h-4 w-4" />
                      {isAnalyzing ? "Analyzing..." : "Start ML Analysis"}
                    </Button>
                  </div>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Analysis Progress */}
          {isAnalyzing && (
            <Card className="border-2 shadow-xl shadow-primary/5 animate-in slide-in-from-bottom-4 duration-500">
              <CardHeader>
                <CardTitle className="flex items-center gap-3 text-xl">
                  <div className="relative">
                    <div className="absolute inset-0 bg-primary/20 blur-lg rounded-full animate-pulse"></div>
                    <Brain className="h-6 w-6 text-primary relative z-10 animate-pulse" />
                  </div>
                  AI Analysis in Progress
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-6">
                  <div className="relative">
                    <Progress value={progress} className="w-full h-3" />
                    <div className="absolute inset-0 flex items-center justify-center">
                      <span className="text-xs font-semibold text-foreground/80">{progress}%</span>
                    </div>
                  </div>
                  <div className="text-center space-y-2">
                    <p className="text-base font-medium text-foreground">
                      {progress < 20 && "Preprocessing DNA sequences..."}
                      {progress >= 20 && progress < 40 && "Running variant calling algorithms..."}
                      {progress >= 40 && progress < 60 && "Applying machine learning models..."}
                      {progress >= 60 && progress < 80 && "Analyzing pathogenicity scores..."}
                      {progress >= 80 && "Generating clinical interpretations..."}
                    </p>
                    <p className="text-sm text-muted-foreground">This may take a few moments</p>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Results Section */}
          {analysisComplete && (
            <Card className="border-2 shadow-xl shadow-primary/5 animate-in slide-in-from-bottom-4 duration-500">
              <CardHeader className="pb-4">
                <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                  <div className="space-y-1">
                    <CardTitle className="flex items-center gap-3 text-2xl">
                      <div className="p-2 rounded-full bg-success/10">
                        <CheckCircle className="h-6 w-6 text-success" />
                      </div>
                      Analysis Complete
                    </CardTitle>
                    <CardDescription className="text-base">
                      {results.length > 0
                        ? `Found ${results.length} significant genetic variant${results.length > 1 ? 's' : ''}`
                        : "No pathogenic variants detected in the analyzed data"}
                    </CardDescription>
                  </div>
                  {results.length > 0 && (
                    <Button 
                      variant="outline" 
                      size="lg" 
                      onClick={exportToPDF}
                      className="border-primary/20 hover:bg-primary/10 hover:border-primary/40 transition-all duration-300 shadow-sm hover:shadow-md"
                    >
                      <Download className="h-4 w-4 mr-2" />
                      Export Report
                    </Button>
                  )}
                </div>
              </CardHeader>
              <CardContent>
                {results.length > 0 ? (
                  <Tabs defaultValue="variants" className="w-full">
                    <TabsList className="grid w-full grid-cols-3 bg-muted/50 p-1.5 rounded-lg">
                      <TabsTrigger value="variants" className="data-[state=active]:bg-background data-[state=active]:shadow-sm transition-all duration-200">Variants</TabsTrigger>
                      <TabsTrigger value="summary" className="data-[state=active]:bg-background data-[state=active]:shadow-sm transition-all duration-200">Summary</TabsTrigger>
                      <TabsTrigger value="recommendations" className="data-[state=active]:bg-background data-[state=active]:shadow-sm transition-all duration-200">Actions</TabsTrigger>
                    </TabsList>

                    <TabsContent value="variants" className="space-y-6 mt-6">
                      {results.map((result, index) => (
                        <Card 
                          key={result.id} 
                          className="border-l-4 border-l-primary shadow-lg hover:shadow-xl transition-all duration-300 animate-in slide-in-from-left-4"
                          style={{ animationDelay: `${index * 100}ms` }}
                        >
                          <CardHeader className="pb-4">
                            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                              <div className="space-y-2 flex-1">
                                <CardTitle className="text-xl font-bold">{result.condition}</CardTitle>
                                <CardDescription className="font-mono text-sm bg-muted/50 px-3 py-1.5 rounded-md inline-block">
                                  {result.variant} • Chr{result.chromosome}:{result.position.toLocaleString()}
                                </CardDescription>
                              </div>
                              <div className="flex flex-wrap items-center gap-2">
                                <Badge className={`${getRiskColor(result.riskLevel)} text-xs px-3 py-1.5 font-semibold shadow-sm`}>
                                  <span className="mr-1.5">{getRiskIcon(result.riskLevel)}</span>
                                  {result.riskLevel.toUpperCase()} RISK
                                </Badge>
                                <Badge variant="outline" className="text-xs px-3 py-1.5 font-medium">
                                  {result.confidence}% confidence
                                </Badge>
                              </div>
                            </div>
                          </CardHeader>
                          <CardContent className="space-y-5 pt-2">
                            <div className="p-4 bg-muted/30 rounded-lg border border-border/50">
                              <h4 className="font-semibold text-sm mb-2 text-foreground flex items-center gap-2">
                                <div className="w-1.5 h-1.5 rounded-full bg-primary"></div>
                                Variant Details
                              </h4>
                              <p className="text-sm font-mono bg-background px-3 py-2 rounded border">{result.variant}</p>
                            </div>
                            <div className="p-4 bg-muted/30 rounded-lg border border-border/50">
                              <h4 className="font-semibold text-sm mb-2 text-foreground flex items-center gap-2">
                                <div className="w-1.5 h-1.5 rounded-full bg-primary"></div>
                                Clinical Significance
                              </h4>
                              <p className="text-sm text-muted-foreground leading-relaxed">{result.description}</p>
                            </div>
                            <div className="p-4 bg-muted/30 rounded-lg border border-border/50">
                              <h4 className="font-semibold text-sm mb-3 text-foreground flex items-center gap-2">
                                <div className="w-1.5 h-1.5 rounded-full bg-primary"></div>
                                Recommendations
                              </h4>
                              <ul className="text-sm space-y-2.5">
                                {result.recommendations.map((rec, recIndex) => (
                                  <li key={recIndex} className="flex items-start gap-3">
                                    <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                    <span className="text-muted-foreground leading-relaxed">{rec}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          </CardContent>
                        </Card>
                      ))}
                    </TabsContent>

                    <TabsContent value="summary" className="space-y-6 mt-6">
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                        <Card className="border-2 border-destructive/20 shadow-lg hover:shadow-xl transition-all duration-300 hover:scale-105">
                          <CardContent className="p-8 text-center">
                            <div className="mb-4 mx-auto w-16 h-16 rounded-full bg-destructive/10 flex items-center justify-center">
                              <AlertTriangle className="h-8 w-8 text-destructive" />
                            </div>
                            <div className="text-4xl font-bold text-destructive mb-2">
                              {results.filter((r) => r.riskLevel === "high").length}
                            </div>
                            <div className="text-sm font-medium text-muted-foreground uppercase tracking-wide">High Risk Variants</div>
                          </CardContent>
                        </Card>
                        <Card className="border-2 border-warning/20 shadow-lg hover:shadow-xl transition-all duration-300 hover:scale-105">
                          <CardContent className="p-8 text-center">
                            <div className="mb-4 mx-auto w-16 h-16 rounded-full bg-warning/10 flex items-center justify-center">
                              <Clock className="h-8 w-8 text-warning" />
                            </div>
                            <div className="text-4xl font-bold text-warning mb-2">
                              {results.filter((r) => r.riskLevel === "medium").length}
                            </div>
                            <div className="text-sm font-medium text-muted-foreground uppercase tracking-wide">Medium Risk Variants</div>
                          </CardContent>
                        </Card>
                        <Card className="border-2 border-success/20 shadow-lg hover:shadow-xl transition-all duration-300 hover:scale-105">
                          <CardContent className="p-8 text-center">
                            <div className="mb-4 mx-auto w-16 h-16 rounded-full bg-success/10 flex items-center justify-center">
                              <CheckCircle className="h-8 w-8 text-success" />
                            </div>
                            <div className="text-4xl font-bold text-success mb-2">
                              {results.filter((r) => r.riskLevel === "low").length}
                            </div>
                            <div className="text-sm font-medium text-muted-foreground uppercase tracking-wide">Low Risk Variants</div>
                          </CardContent>
                        </Card>
                      </div>
                    </TabsContent>

                    <TabsContent value="recommendations" className="space-y-6 mt-6">
                      <Alert className="border-2 border-warning/20 bg-warning/5 shadow-sm">
                        <AlertTriangle className="h-5 w-5 text-warning" />
                        <AlertDescription className="text-base">
                          <strong className="text-foreground">Important:</strong> These results are for research purposes only and should not be
                          used for clinical decision-making without consultation with a qualified healthcare provider or
                          genetic counselor.
                        </AlertDescription>
                      </Alert>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                        <Card className="border-2 shadow-lg hover:shadow-xl transition-all duration-300">
                          <CardHeader className="pb-4">
                            <CardTitle className="text-xl flex items-center gap-2">
                              <div className="p-1.5 rounded-lg bg-primary/10">
                                <Clock className="h-5 w-5 text-primary" />
                              </div>
                              Immediate Actions
                            </CardTitle>
                          </CardHeader>
                          <CardContent>
                            <ul className="space-y-3 text-sm">
                              <li className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/50 transition-colors">
                                <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                <span className="text-muted-foreground leading-relaxed">Schedule genetic counseling consultation</span>
                              </li>
                              <li className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/50 transition-colors">
                                <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                <span className="text-muted-foreground leading-relaxed">Share results with your primary healthcare provider</span>
                              </li>
                              <li className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/50 transition-colors">
                                <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                <span className="text-muted-foreground leading-relaxed">Consider confirmatory testing through clinical laboratory</span>
                              </li>
                            </ul>
                          </CardContent>
                        </Card>

                        <Card className="border-2 shadow-lg hover:shadow-xl transition-all duration-300">
                          <CardHeader className="pb-4">
                            <CardTitle className="text-xl flex items-center gap-2">
                              <div className="p-1.5 rounded-lg bg-primary/10">
                                <Brain className="h-5 w-5 text-primary" />
                              </div>
                              Long-term Monitoring
                            </CardTitle>
                          </CardHeader>
                          <CardContent>
                            <ul className="space-y-3 text-sm">
                              <li className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/50 transition-colors">
                                <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                <span className="text-muted-foreground leading-relaxed">Establish enhanced screening protocols based on risk factors</span>
                              </li>
                              <li className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/50 transition-colors">
                                <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                <span className="text-muted-foreground leading-relaxed">Discuss family cascade testing options</span>
                              </li>
                              <li className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/50 transition-colors">
                                <span className="text-primary mt-0.5 font-bold text-lg leading-none">•</span>
                                <span className="text-muted-foreground leading-relaxed">Stay informed about emerging treatments and research</span>
                              </li>
                            </ul>
                          </CardContent>
                        </Card>
                      </div>
                    </TabsContent>
                  </Tabs>
                ) : (
                  <div className="text-center py-12 space-y-6 animate-in fade-in duration-500">
                    <div className="mx-auto w-20 h-20 bg-success/10 rounded-full flex items-center justify-center shadow-lg">
                      <CheckCircle className="h-10 w-10 text-success" />
                    </div>
                    <div className="space-y-3">
                      <h3 className="text-2xl font-bold">No Pathogenic Variants Detected</h3>
                      <p className="text-muted-foreground mt-2 max-w-md mx-auto text-base leading-relaxed">
                        The ML analysis completed successfully but did not identify any pathogenic variants associated
                        with the following conditions in your genetic data:
                      </p>
                      <div className="mt-6 text-sm text-muted-foreground max-w-2xl mx-auto">
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-left">
                          {["Hereditary Breast Cancer", "Li-Fraumeni Syndrome", "Cystic Fibrosis", "Huntington's Disease", "Marfan Syndrome", "Alzheimer's Disease", "Hypertrophic Cardiomyopathy"].map((condition, idx) => (
                            <div key={idx} className="flex items-center gap-2 p-2 rounded-lg hover:bg-muted/50 transition-colors">
                              <span className="text-success">✓</span>
                              <span>{condition}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                    <Alert className="max-w-md mx-auto border-2 border-success/20 bg-success/5 shadow-sm">
                      <AlertTriangle className="h-5 w-5 text-success" />
                      <AlertDescription className="text-base">
                        This result indicates that no concerning variants were found for the analyzed conditions.
                        However, this does not rule out all genetic risks. Consult with a genetic counselor for
                        comprehensive evaluation.
                      </AlertDescription>
                    </Alert>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </main>
    </div>
  )
}
