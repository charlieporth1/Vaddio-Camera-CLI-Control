#!/bin/bash
export SCRIPT_DIR=`realpath $0`
export SCRIPT_DIR=`dirname $SCRIPT_DIR`
cd $SCRIPT_DIR

./vaddio_control.py stream get

./vaddio_control.py stream off
./vaddio_control.py stream off

sleep 1
./vaddio_control.py stream on
./vaddio_control.py stream on

sleep 5
./vaddio_control.py stream on
./vaddio_control.py stream on

sleep 5
./vaddio_control.py stream on
./vaddio_control.py stream on

./vaddio_control.py stream get
