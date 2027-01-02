// Independent, precomputed variations of LF-002. No workspace identifiers or session data.
type Example = {
  title: string;
  buyer: "Atlas Technologies" | "Birch Industries";
  price: number;
  accepted: number;
  available: number;
  tolerance: number;
  route: "Human review" | "Hold" | "Manager review";
  findings: readonly ("quantity" | "price" | "budget")[];
  explanation: string;
  next: string;
};

export const examples: readonly Example[] = [
  {
    title: "Clean match",
    buyer: "Atlas Technologies",
    price: 5000,
    accepted: 10,
    available: 60000,
    tolerance: 2,
    route: "Human review",
    findings: [],
    explanation:
      "All ten chairs arrived at the agreed rate. The ₹50,000 invoice fits the available budget with ₹10,000 left over.",
    next: "A reviewer checks the supporting documents before deciding whether to approve.",
  },
  {
    title: "Quantity gap",
    buyer: "Birch Industries",
    price: 5200,
    accepted: 8,
    available: 60000,
    tolerance: 5,
    route: "Hold",
    findings: ["quantity"],
    explanation:
      "The supplier billed ten chairs. Receiving confirmed eight. The ₹12,000 gap includes ₹10,000 for two unreceived chairs and ₹2,000 in price increases. Birch allows the 4% increase.",
    next: "Request the missing receipt or a corrected invoice before releasing the hold.",
  },
  {
    title: "Price increase",
    buyer: "Atlas Technologies",
    price: 5200,
    accepted: 10,
    available: 60000,
    tolerance: 2,
    route: "Manager review",
    findings: ["price"],
    explanation:
      "The supplier charged ₹200 more per chair. That 4% increase exceeds the Atlas limit of 2% and adds ₹2,000 to the order.",
    next: "A manager checks the rate change against the supplier agreement.",
  },
  {
    title: "Budget shortfall",
    buyer: "Atlas Technologies",
    price: 5000,
    accepted: 10,
    available: 46000,
    tolerance: 2,
    route: "Hold",
    findings: ["budget"],
    explanation:
      "The order and receipt match. Operations has spent ₹54,000 of its ₹1,00,000 allocation. The ₹50,000 invoice exceeds the remaining budget by ₹4,000.",
    next: "Ask Finance to verify the allocation before the invoice can move forward.",
  },
];
