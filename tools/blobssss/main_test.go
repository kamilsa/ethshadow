package main

import "testing"

func TestMakeSidecarGeneratesFreshBlobHashes(t *testing.T) {
	first, err := makeSidecar(1)
	if err != nil {
		t.Fatalf("makeSidecar first call: %v", err)
	}
	second, err := makeSidecar(1)
	if err != nil {
		t.Fatalf("makeSidecar second call: %v", err)
	}

	firstHashes := blobHashes(first)
	secondHashes := blobHashes(second)
	if len(firstHashes) != 1 || len(secondHashes) != 1 {
		t.Fatalf("unexpected hash counts: first=%d second=%d", len(firstHashes), len(secondHashes))
	}
	if firstHashes[0] == secondHashes[0] {
		t.Fatalf("expected fresh sidecars to produce different blob hashes")
	}
}
