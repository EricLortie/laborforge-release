import React from 'react'
import { DiscoveryCarousel } from './DiscoveryCarousel'
import { PublicJobInstall, PublicJobTemplate } from '../../types/jobs'
import { PublicJobCard } from './PublicJobCard'


interface JobCarouselProps {
  title: string;
  subtitle?: string;
  jobs: (PublicJobTemplate | PublicJobInstall)[];
  /** When true, displays cards in a grid layout instead of a scrollable carousel */
  gridLayout?: boolean;
  /** Enable premium visual effects for landing page usage */
  premium?: boolean;
}

export function JobCarousel({
  title,
  subtitle,
  jobs,
  gridLayout = false,
  premium = false,
}: JobCarouselProps) {
  return (
    <DiscoveryCarousel
      title={title}
      subtitle={subtitle}
      items={jobs}
      gridLayout={gridLayout}
      cardSize="wide"
      getItemKey={(job) => {
        // Get a unique ID (template vs install)
        const jobId = job.id;
        const templateId = 'template' in job ? job.template.id : job.id;
        return `job-${jobId}-${templateId}`;
      }}
      renderCard={(job) => (
        <PublicJobCard
          job={job}
          variant="catalog"
          showEcosystem={false}
          premium={premium}
        />
      )}
    />
  );
}
