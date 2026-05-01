package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/rand"
	"crypto/sha256"
	"flag"
	"fmt"
	"log"
	"math/big"
	"strings"
	"time"

	"github.com/ethereum/go-ethereum/common"
	"github.com/ethereum/go-ethereum/core/types"
	"github.com/ethereum/go-ethereum/crypto"
	"github.com/ethereum/go-ethereum/crypto/kzg4844"
	"github.com/ethereum/go-ethereum/ethclient"
	"github.com/ethereum/go-ethereum/params"
	"github.com/holiman/uint256"
)

type endpoint struct {
	url    string
	client *ethclient.Client
}

func main() {
	var (
		minPerSlot   = flag.Int("min", 4, "minimum blobs to publish per slot")
		maxPerSlot   = flag.Int("max", 4, "maximum blobs to publish per slot")
		privateKey   = flag.String("key", "", "hex-encoded sender private key")
		rpcs         = flag.String("rpcs", "", "comma-separated execution JSON-RPC endpoints")
		slotDuration = flag.Duration("slot-duration", 12*time.Second, "slot duration")
	)
	flag.Parse()

	if *privateKey == "" || *rpcs == "" {
		log.Fatal("--key and --rpcs are required")
	}
	if *minPerSlot < 1 || *maxPerSlot < *minPerSlot || *maxPerSlot > params.BlobTxMaxBlobs {
		log.Fatalf("invalid blob range min=%d max=%d; max supported by this geth build is %d", *minPerSlot, *maxPerSlot, params.BlobTxMaxBlobs)
	}

	key, err := crypto.HexToECDSA(strings.TrimPrefix(*privateKey, "0x"))
	if err != nil {
		log.Fatalf("invalid private key: %v", err)
	}
	from := crypto.PubkeyToAddress(key.PublicKey)

	endpoints, err := dialEndpoints(strings.Split(*rpcs, ","))
	if err != nil {
		log.Fatal(err)
	}
	defer func() {
		for _, endpoint := range endpoints {
			endpoint.client.Close()
		}
	}()

	sidecars := make(map[int]*types.BlobTxSidecar)
	for count := *minPerSlot; count <= *maxPerSlot; count++ {
		sidecars[count], err = makeSidecar(count)
		if err != nil {
			log.Fatalf("failed to prepare %d-blob sidecar: %v", count, err)
		}
	}

	log.Printf("blobssss started sender=%s endpoints=%d blobs_per_slot=%d..%d", from, len(endpoints), *minPerSlot, *maxPerSlot)
	ticker := time.NewTicker(*slotDuration)
	defer ticker.Stop()
	for slot := uint64(0); ; slot++ {
		count := *minPerSlot
		if *maxPerSlot > *minPerSlot {
			count += int(slot % uint64(*maxPerSlot-*minPerSlot+1))
		}
		if err := publish(context.Background(), endpoints, key, from, sidecars[count]); err != nil {
			log.Printf("publish failed: %v", err)
		}
		<-ticker.C
	}
}

func dialEndpoints(urls []string) ([]endpoint, error) {
	endpoints := make([]endpoint, 0, len(urls))
	var errs []string
	for _, url := range urls {
		url = strings.TrimSpace(url)
		if url == "" {
			continue
		}
		client, err := ethclient.Dial(url)
		if err != nil {
			errs = append(errs, fmt.Sprintf("%s: %v", url, err))
			continue
		}
		endpoints = append(endpoints, endpoint{url: url, client: client})
	}
	if len(endpoints) == 0 {
		return nil, fmt.Errorf("no usable RPC endpoints: %s", strings.Join(errs, "; "))
	}
	return endpoints, nil
}

func publish(parent context.Context, endpoints []endpoint, key *ecdsa.PrivateKey, from common.Address, sidecar *types.BlobTxSidecar) error {
	ctx, cancel := context.WithTimeout(parent, 8*time.Second)
	defer cancel()

	ready, chainID, nonce, gasTipCap, gasFeeCap, blobFeeCap, err := txParams(ctx, endpoints, from)
	if err != nil {
		return err
	}

	signed, err := signBlobTx(key, chainID, nonce, from, gasTipCap, gasFeeCap, blobFeeCap, sidecar)
	if err != nil {
		return err
	}

	var sent int
	var errs []string
	for _, endpoint := range endpoints {
		err := endpoint.client.SendTransaction(ctx, signed)
		if err == nil || strings.Contains(err.Error(), "already known") || strings.Contains(err.Error(), "already imported") {
			sent++
			continue
		}
		errs = append(errs, fmt.Sprintf("%s: %v", endpoint.url, err))
	}
	if sent == 0 {
		return fmt.Errorf("tx %s rejected by all endpoints after params from %s: %s", signed.Hash(), ready.url, strings.Join(errs, "; "))
	}
	log.Printf("published tx=%s nonce=%d blobs=%d via=%d/%d", signed.Hash(), nonce, len(sidecar.Blobs), sent, len(endpoints))
	return nil
}

func txParams(ctx context.Context, endpoints []endpoint, from common.Address) (endpoint, *big.Int, uint64, *uint256.Int, *uint256.Int, *uint256.Int, error) {
	var errs []string
	for _, endpoint := range endpoints {
		chainID, err := endpoint.client.ChainID(ctx)
		if err != nil {
			errs = append(errs, fmt.Sprintf("%s chain_id: %v", endpoint.url, err))
			continue
		}
		nonce, err := endpoint.client.PendingNonceAt(ctx, from)
		if err != nil {
			errs = append(errs, fmt.Sprintf("%s nonce: %v", endpoint.url, err))
			continue
		}
		header, err := endpoint.client.HeaderByNumber(ctx, nil)
		if err != nil {
			errs = append(errs, fmt.Sprintf("%s header: %v", endpoint.url, err))
			continue
		}
		tip, err := endpoint.client.SuggestGasTipCap(ctx)
		if err != nil || tip == nil || tip.Sign() == 0 {
			tip = big.NewInt(params.GWei)
		}
		baseFee := header.BaseFee
		if baseFee == nil || baseFee.Sign() == 0 {
			baseFee = big.NewInt(params.GWei)
		}
		blobBaseFee, err := endpoint.client.BlobBaseFee(ctx)
		if err != nil || blobBaseFee == nil || blobBaseFee.Sign() == 0 {
			blobBaseFee = big.NewInt(params.BlobTxMinBlobGasprice)
		}

		gasFeeCap := new(big.Int).Add(new(big.Int).Mul(baseFee, big.NewInt(2)), tip)
		blobFeeCap := new(big.Int).Mul(blobBaseFee, big.NewInt(2))
		if blobFeeCap.Cmp(big.NewInt(params.BlobTxMinBlobGasprice)) < 0 {
			blobFeeCap = big.NewInt(params.BlobTxMinBlobGasprice)
		}

		return endpoint,
			chainID,
			nonce,
			uint256.MustFromBig(tip),
			uint256.MustFromBig(gasFeeCap),
			uint256.MustFromBig(blobFeeCap),
			nil
	}
	return endpoint{}, nil, 0, nil, nil, nil, fmt.Errorf("no endpoint ready: %s", strings.Join(errs, "; "))
}

func signBlobTx(key *ecdsa.PrivateKey, chainID *big.Int, nonce uint64, to common.Address, gasTipCap, gasFeeCap, blobFeeCap *uint256.Int, sidecar *types.BlobTxSidecar) (*types.Transaction, error) {
	tx := types.NewTx(&types.BlobTx{
		ChainID:    uint256.MustFromBig(chainID),
		Nonce:      nonce,
		GasTipCap:  gasTipCap,
		GasFeeCap:  gasFeeCap,
		Gas:        21000,
		To:         to,
		Value:      uint256.NewInt(0),
		BlobFeeCap: blobFeeCap,
		BlobHashes: blobHashes(sidecar),
		Sidecar:    sidecar.Copy(),
	})
	return types.SignTx(tx, types.LatestSignerForChainID(chainID), key)
}

func makeSidecar(count int) (*types.BlobTxSidecar, error) {
	blobs := make([]kzg4844.Blob, count)
	commitments := make([]kzg4844.Commitment, count)
	proofs := make([]kzg4844.Proof, count)
	for i := 0; i < count; i++ {
		if err := fillBlob(&blobs[i]); err != nil {
			return nil, err
		}
		commitment, err := kzg4844.BlobToCommitment(&blobs[i])
		if err != nil {
			return nil, err
		}
		proof, err := kzg4844.ComputeBlobProof(&blobs[i], commitment)
		if err != nil {
			return nil, err
		}
		commitments[i] = commitment
		proofs[i] = proof
	}
	return types.NewBlobTxSidecar(types.BlobSidecarVersion0, blobs, commitments, proofs), nil
}

func fillBlob(blob *kzg4844.Blob) error {
	for i := 0; i < len(blob); i += 32 {
		if _, err := rand.Read(blob[i+1 : i+32]); err != nil {
			return err
		}
	}
	if _, err := rand.Read(blob[:1]); err != nil {
		return err
	}
	blob[0] = 0
	return nil
}

func blobHashes(sidecar *types.BlobTxSidecar) []common.Hash {
	hashes := make([]common.Hash, len(sidecar.Commitments))
	hasher := sha256.New()
	for i := range sidecar.Commitments {
		hashes[i] = kzg4844.CalcBlobHashV1(hasher, &sidecar.Commitments[i])
	}
	return hashes
}
