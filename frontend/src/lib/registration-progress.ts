import type { AgentProfile } from "@/lib/agent-api";
import {
  hasCompleteDocumentSet,
  type DiditKycStatus,
  type KycDocument,
} from "@/lib/kyc-api";

export type RegistrationProgress = {
  step: "details" | "documents" | "biometric" | "review" | "complete";
  eyebrow: string;
  title: string;
  description: string;
  actionLabel: string | null;
  href: string | null;
};

export function profileNeedsIdentityDetails(profile: AgentProfile): boolean {
  return !(
    profile.first_name &&
    profile.last_name &&
    profile.date_of_birth &&
    profile.primary_residence &&
    profile.nationality &&
    profile.avatar_variant
  );
}

export function getRegistrationProgress(
  profile: AgentProfile,
  documents: readonly KycDocument[],
  diditCheck: DiditKycStatus | null,
): RegistrationProgress {
  if (profileNeedsIdentityDetails(profile)) {
    return {
      step: "details",
      eyebrow: "Step 1 of 3",
      title: "Finish your personal details.",
      description: "Add the remaining information before submitting documents.",
      actionLabel: "Complete your details",
      href: "/dashboard",
    };
  }

  if (profile.status === "approved") {
    return {
      step: "complete",
      eyebrow: "Profile status",
      title: "Your profile has been approved.",
      description: "Your identity verification is complete.",
      actionLabel: null,
      href: null,
    };
  }

  if (profile.status === "rejected") {
    return {
      step: "review",
      eyebrow: "Profile status",
      title: "Your profile was rejected.",
      description: "Review any feedback from Verity before submitting a new verification request.",
      actionLabel: null,
      href: null,
    };
  }

  if (profile.status === "suspended") {
    return {
      step: "review",
      eyebrow: "Profile status",
      title: "Your profile is unavailable.",
      description: "Please contact support for help with your verification.",
      actionLabel: null,
      href: null,
    };
  }

  if (!hasCompleteDocumentSet(documents)) {
    return {
      step: "documents",
      eyebrow: "Step 2 of 3",
      title: "Continue your document upload.",
      description:
        "Upload both required identity documents to unlock face verification.",
      actionLabel: "Continue to documents",
      href: "/documents",
    };
  }

  if (profile.status === "pending") {
    return {
      step: "documents",
      eyebrow: "Step 2 of 3",
      title: "Submit your identity document.",
      description:
        "Your documents are saved. Start document verification to continue to face verification.",
      actionLabel: "Continue to documents",
      href: "/documents",
    };
  }

  if (!diditCheck || diditCheck.check_status === "failed") {
    return {
      step: "biometric",
      eyebrow: "Step 3 of 3",
      title:
        diditCheck?.check_status === "failed"
          ? "Restart face verification."
          : "Continue to face verification.",
      description:
        "Complete Didit’s hosted face-match and liveness check before your profile enters review.",
      actionLabel:
        diditCheck?.check_status === "failed"
          ? "Restart face verification"
          : "Continue to face verification",
      href: "/biometric",
    };
  }

  if (diditCheck.can_resume) {
    return {
      step: "biometric",
      eyebrow: "Step 3 of 3",
      title: "Resume face verification.",
      description:
        "Your Didit session is still open. Continue from the secure step where you left off.",
      actionLabel: "Resume face verification",
      href: "/biometric",
    };
  }

  return {
    step: "review",
    eyebrow: "Profile status",
    title: "Your profile is being reviewed.",
    description:
      "Your verification submission is complete. We will update your status after review.",
    actionLabel: null,
    href: null,
  };
}
