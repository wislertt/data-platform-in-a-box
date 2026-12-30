package simulator

import (
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"math/rand/v2"
	"time"
)

// stream gives each use of randomness its own sequence, so a new draw in one never moves another.
func stream(seed int64, date time.Time, name string) *rand.Rand {
	key := sha256.Sum256(fmt.Appendf(nil, "%d/%s/%s", seed, date.Format(time.DateOnly), name))
	return rand.New(rand.NewPCG(binary.BigEndian.Uint64(key[:8]), binary.BigEndian.Uint64(key[8:16])))
}

func pick[T any](random *rand.Rand, values []T) T {
	return values[random.IntN(len(values))]
}
