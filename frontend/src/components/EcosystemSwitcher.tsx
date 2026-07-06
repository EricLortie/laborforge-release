import React, { useEffect, useState } from 'react'
import BusinessIcon from '@mui/icons-material/Business'
import { Box, Typography } from '@mui/material'
import { GameChip } from './game'
import axios from 'axios'
import { useNavigate, useParams } from 'react-router-dom'
import { useEcosystem } from './EcosystemProvider'
import { LoadingIndicator } from './loading'
import POSDropdown from './POSDropdown'
import { useToast } from './ToastContext'

interface UserEcosystem {
  id: number;
  name: string;
  slug: string;
  role: string;
}

export default function EcosystemSwitcher() {
  const { slug: currentSlug } = useParams<{ slug: string }>();
  const { name: currentEcosystemName } = useEcosystem();
  const navigate = useNavigate();
  const { showToast } = useToast();
  
  const [ecosystems, setEcosystems] = useState<UserEcosystem[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedEcosystem, setSelectedEcosystem] = useState<string>(currentSlug || '');

  const fetchUserEcosystems = async () => {
    setLoading(true);
    try {
      const res = await axios.get('/api/user/ecosystems');
      setEcosystems(res.data || []);
    } catch (err: any) {
      showToast('Failed to load ecosystems', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchUserEcosystems();
  }, []);

  useEffect(() => {
    setSelectedEcosystem(currentSlug || '');
  }, [currentSlug]);

  const handleEcosystemChange = (newSlug: string) => {
    if (newSlug === selectedEcosystem) return;
    
    setSelectedEcosystem(newSlug);
    navigate(`/ecosystem/${newSlug}/dashboard`, { replace: true });
  };

  if (loading) {
    return (
      <Box sx={{ py: 1 }}>
        <LoadingIndicator variant="inline" message="Loading ecosystems..." size={16} />
      </Box>
    );
  }

  if (ecosystems.length === 0) {
    return (
      <Box sx={{ p: 1 }}>
        <Typography variant="body2" color="text.secondary" align="center">
          No ecosystems available
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ p: 1 }}>
      <POSDropdown
        label="Current Ecosystem"
        value={selectedEcosystem}
        onChange={handleEcosystemChange}
        options={ecosystems.map((ecosystem) => ({
          value: ecosystem.slug,
          label: `${ecosystem.name} (${ecosystem.role})`
        }))}
        variant="compact"
        fullWidth
      />
    </Box>
  );
} 