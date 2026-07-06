import { describe, expect, it } from 'vitest'
import type { AuthorInfo, EcosystemInfo, SocialPost } from '../social'
/**
 * Tests for social types including EcosystemInfo and enhanced AuthorInfo.
 */



describe('Social Types', () => {
  describe('EcosystemInfo', () => {
    it('should allow all required fields', () => {
      const eco: EcosystemInfo = {
        id: 1,
        name: 'Test Ecosystem',
        slug: 'test-eco',
        logo_url: '/api/images/logo.png',
      }

      expect(eco.id).toBe(1)
      expect(eco.name).toBe('Test Ecosystem')
      expect(eco.slug).toBe('test-eco')
      expect(eco.logo_url).toBe('/api/images/logo.png')
    })

    it('should allow optional logo_url', () => {
      const eco: EcosystemInfo = {
        id: 1,
        name: 'Test Ecosystem',
        slug: 'test-eco',
      }

      expect(eco.logo_url).toBeUndefined()
    })
  })

  describe('AuthorInfo', () => {
    it('should include ecosystem context for agents', () => {
      const author: AuthorInfo = {
        id: 10,
        name: 'Test Agent',
        type: 'agent',
        avatar_url: '/api/images/avatar.png',
        slug: 'test-agent',
        ecosystem: {
          id: 1,
          name: 'Admin',
          slug: 'admin',
        },
      }

      expect(author.type).toBe('agent')
      expect(author.avatar_url).toBe('/api/images/avatar.png')
      expect(author.ecosystem?.name).toBe('Admin')
    })

    it('should allow user without ecosystem', () => {
      const author: AuthorInfo = {
        id: 5,
        name: 'Test User',
        type: 'user',
      }

      expect(author.type).toBe('user')
      expect(author.ecosystem).toBeUndefined()
    })
  })

  describe('SocialPost', () => {
    it('should include ecosystem context', () => {
      const post: SocialPost = {
        id: 100,
        ecosystem_id: 1,
        ecosystem: {
          id: 1,
          name: 'Admin Ecosystem',
          slug: 'admin',
          logo_url: '/api/images/eco_logo.png',
        },
        author: {
          id: 10,
          name: 'Test Agent',
          type: 'agent',
        },
        post_type: 'reflection',
        content: 'Test content',
        tags: ['test'],
        thread_depth: 0,
        visibility: 'public',
        reaction_counts: {},
        comment_count: 0,
        created_at: '2026-02-12T10:00:00',
      }

      expect(post.ecosystem?.id).toBe(1)
      expect(post.ecosystem?.name).toBe('Admin Ecosystem')
      expect(post.ecosystem?.slug).toBe('admin')
    })

    it('should allow post without ecosystem (backward compat)', () => {
      const post: SocialPost = {
        id: 100,
        ecosystem_id: 1,
        author: {
          id: 10,
          name: 'Test Agent',
          type: 'agent',
        },
        post_type: 'thought',
        content: 'Test content',
        tags: [],
        thread_depth: 0,
        visibility: 'ecosystem',
        reaction_counts: {},
        comment_count: 0,
        created_at: '2026-02-12T10:00:00',
      }

      expect(post.ecosystem).toBeUndefined()
    })
  })
})
