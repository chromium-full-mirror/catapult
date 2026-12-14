# Copyright 2017 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from __future__ import print_function
from __future__ import division
from __future__ import absolute_import

from dashboard.pinpoint.models.change import repository
from dashboard.pinpoint import test


class RepositoryTest(test.TestCase):

  def testRepositoryUrl(self):
    self.assertEqual(repository.RepositoryUrl('chromium'), test.CHROMIUM_URL)

  def testRepositoryUrlRaisesWithUnknownName(self):
    with self.assertRaises(KeyError):
      repository.RepositoryUrl('not chromium')

  def testRepositoryUrlRaisesWithDisallowedStoredUrl(self):
    repository.Repository(id='v8', urls=['https://example.com/v8']).put()
    with self.assertRaises(KeyError):
      repository.RepositoryUrl('v8')

  def testRepository(self):
    name = repository.RepositoryName(test.CHROMIUM_URL + '.git')
    self.assertEqual(name, 'chromium')

  def testRepositoryRaisesWithUnknownUrl(self):
    with self.assertRaises(KeyError):
      repository.RepositoryName('https://googlesource.com/nonexistent/repo')

  def testAddRepository(self):
    url = 'https://chromium.googlesource.com/new/repo'
    name = repository.RepositoryName(url + '.git', add_if_missing=True)
    self.assertEqual(name, 'repo')

    self.assertEqual(repository.RepositoryUrl('repo'), url)
    self.assertEqual(repository.RepositoryName(url), 'repo')

  def testAddRepositoryRaisesWithDuplicateName(self):
    other_url = 'https://chromium.googlesource.com/other/chromium'
    with self.assertRaises(repository.RepositoryNameCollisionError):
      repository.RepositoryName(other_url, add_if_missing=True)

    self.assertEqual(repository.RepositoryUrl('chromium'), test.CHROMIUM_URL)
    with self.assertRaises(KeyError):
      repository.RepositoryName(other_url)

  def testAddRepositoryRejectsDisallowedHost(self):
    for url in ('https://example.com/chromium', 'https://example.com/repo'):
      with self.assertRaises(ValueError):
        repository.RepositoryName(url, add_if_missing=True)

    self.assertEqual(repository.RepositoryUrl('chromium'), test.CHROMIUM_URL)
    with self.assertRaises(KeyError):
      repository.RepositoryUrl('repo')

  def testAddRepositoryRejectsStoredDisallowedUrl(self):
    repository.Repository(id='evil', urls=['https://example.com/evil']).put()
    with self.assertRaises(ValueError):
      repository.RepositoryName('https://example.com/evil', add_if_missing=True)

  def testAddRepositoryTrailingSlashAndMixedCase(self):
    url = ('https://Chromium.GoogleSource.com/external/github.com/googlevr/'
           'cardboard/')
    name = repository.RepositoryName(url, add_if_missing=True)
    self.assertEqual(name, 'cardboard')
    self.assertEqual(
        repository.RepositoryUrl('cardboard'),
        'https://chromium.googlesource.com/external/github.com/googlevr/'
        'cardboard')
    self.assertEqual(
        repository.RepositoryName(
            'https://CHROMIUM.googlesource.com/external/github.com/googlevr/'
            'cardboard.git/',
            add_if_missing=True), 'cardboard')

  def testIsAllowedRepositoryUrl(self):
    allowed = (
        test.CHROMIUM_URL,
        'https://chrome-internal.googlesource.com/clank/internal/apps',
        'https://skia.googlesource.com/external/github.com/KhronosGroup/'
        'SPIRV-Tools',
        'https://Chromium.GoogleSource.com/v8/v8',
        'https://chromium.googlesource.com/external/github.com/googlevr/'
        'cardboard/',
    )
    for url in allowed:
      self.assertTrue(repository.IsAllowedRepositoryUrl(url), url)

    disallowed = (
        None,
        '',
        'https://example.com/v8',
        'http://chromium.googlesource.com/v8/v8',
        'https://googlesource.com/v8/v8',
        'https://googlesource.com.example.com/v8',
        'https://example.com/.googlesource.com/v8',
        'https://example.com#.googlesource.com/v8',
        'https://example.com?.googlesource.com/v8',
        'https://user@chromium.googlesource.com/v8/v8',
        'https://chromium.googlesource.com@example.com/v8',
        'https://chromium.googlesource.com\\@example.com/v8',
        'https://chromium.googlesource.com:8443/v8/v8',
        'https://chromium.googlesource.com',
        'https://chromium.googlesource.com/',
        'https://chromium.googlesource.com//',
        'https://chromium.googlesource.com//v8',
        'https://chromium.googlesource.com///v8/v8',
        'https://chromium.googlesource.com/v8//v8',
        'https://chromium.googlesource.com/.',
        'https://chromium.googlesource.com/..',
        'https://chromium.googlesource.com/v8/..',
        'https://chromium.googlesource.com/v8/./v8',
        'https://example.com\t.googlesource.com/v8',
        'https://chromium.googlesource.com/v8/v8?x=1',
        'https://example.com%2f.googlesource.com/v8',
        'https://example%2ecom.googlesource.com/v8',
        'https://example.com;.googlesource.com/v8',
        'https://chromium.googlesource.com/v8/%2e%2e/other',
        'https://chromium.googlesource.com/v8;x/v8',
        'https://.googlesource.com/v8',
        'https://a..googlesource.com/v8',
        'https://-a.googlesource.com/v8',
        'https://a_b.googlesource.com/v8',
    )
    for url in disallowed:
      self.assertFalse(repository.IsAllowedRepositoryUrl(url), url)
