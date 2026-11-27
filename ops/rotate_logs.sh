#!/bin/bash
LOG_DIR=$1
cd $LOG_DIR
for f in $(ls *.log); do
  gzip $f
done
